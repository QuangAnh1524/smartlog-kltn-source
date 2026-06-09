"""Loki HTTP API client - query + push."""
import json
import time
import logging
import requests
from urllib.parse import urljoin

log = logging.getLogger("loki")


class LokiClient:
    def __init__(self, base_url, timeout=30):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()

    # ---------- QUERY ----------
    def query_instant(self, logql):
        url = f"{self.base_url}/loki/api/v1/query"
        try:
            r = self.session.get(url, params={"query": logql}, timeout=self.timeout)
            r.raise_for_status()
            return r.json().get("data", {}).get("result", [])
        except Exception as e:
            log.warning("query_instant failed: %s | LogQL=%s", e, logql)
            return []

    def query_range(self, logql, start_ns, end_ns, step="60s"):
        url = f"{self.base_url}/loki/api/v1/query_range"
        params = {"query": logql, "start": start_ns, "end": end_ns, "step": step}
        try:
            r = self.session.get(url, params=params, timeout=self.timeout)
            r.raise_for_status()
            return r.json().get("data", {}).get("result", [])
        except Exception as e:
            log.warning("query_range failed: %s | LogQL=%s", e, logql)
            return []

    @staticmethod
    def _scalar(result):
        """Lay 1 gia tri so duy nhat tu LogQL metric result."""
        if not result:
            return None
        try:
            return float(result[0]["value"][1])
        except (KeyError, IndexError, ValueError, TypeError):
            return None

    def metric(self, logql):
        """Tien ich: query instant tra ve scalar."""
        return self._scalar(self.query_instant(logql))

    # ---------- PUSH ----------
    def push_score(self, score_dict):
        """Day 1 score event vao Loki duoi label score_event=true."""
        url = f"{self.base_url}/loki/api/v1/push"
        service = score_dict.get("service", "unknown")
        ts_ns = str(int(time.time() * 1e9))
        line = json.dumps(score_dict, ensure_ascii=False)
        payload = {
            "streams": [
                {
                    "stream": {
                        "service": service,
                        "level": "SCORE",
                        "maturity": "SCORE_EVENT",
                        "score_event": "true",
                    },
                    "values": [[ts_ns, line]],
                }
            ]
        }
        try:
            r = self.session.post(
                url, json=payload, timeout=self.timeout,
                headers={"Content-Type": "application/json"},
            )
            r.raise_for_status()
        except Exception as e:
            log.error("push_score failed: %s", e)

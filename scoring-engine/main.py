"""
SmartLog Scoring Engine - main daemon
- Moi N giay: query Loki cho tung service, tinh 6 chieu, tong hop,
  day ket qua nguoc ve Loki duoi label score_event=true.
- Khong phu thuoc Zabbix (phien ban single-node cho KLTN).
"""
import os
import sys
import time
import logging
import yaml
import schedule

from loki_client import LokiClient
from dimensions import compute_dimensions
from trend import detect_trend, get_baseline


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
log = logging.getLogger("scoring")


def load_config(path):
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def score_one_service(loki, svc):
    name = svc["name"]
    weights = svc["weights"]
    thresholds = svc["thresholds"]
    window_min = 15

    # Guard: no-data/low-quality data must not be reported as healthy.
    total_logs = loki.metric(
        f'sum(count_over_time({{service="{name}"}}[{window_min}m]))'
    ) or 0.0
    rejected_logs = loki.metric(
        f'sum(count_over_time({{service="REJECTED_LOGS", original="{name}"}}[{window_min}m]))'
    ) or 0.0
    combined = total_logs + rejected_logs
    quality_ratio = total_logs / combined if combined > 0 else 0.0

    if combined < 10:
        trend_label = "UNMONITORED"
        ratio_score = 0
    elif quality_ratio < 0.5:
        trend_label = "LOW_MATURITY"
        ratio_score = int(round(100 * quality_ratio))
    else:
        trend_label = None
        ratio_score = None

    if trend_label is not None:
        return {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "service": name,
            "score_event": True,
            "total_score": ratio_score,
            "s_latency": ratio_score,
            "s_error": ratio_score,
            "s_functional": ratio_score,
            "s_resource": ratio_score,
            "s_anomaly": ratio_score,
            "s_user_impact": ratio_score,
            "trend": trend_label,
            "baseline_24h": 0,
            "log_count_15m": int(total_logs),
            "rejected_15m": int(rejected_logs),
        }

    dims = compute_dimensions(loki, name, window_min, thresholds)
    total = sum(weights[k] * dims[k] for k in weights)
    total = max(0, min(100, int(round(total))))

    baseline = get_baseline(loki, name, hours=24)
    trend = detect_trend(loki, name, total, baseline)

    return {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "service": name,
        "score_event": True,
        "total_score": total,
        "s_latency": dims["latency"],
        "s_error": dims["error"],
        "s_functional": dims["functional"],
        "s_resource": dims["resource"],
        "s_anomaly": dims["anomaly"],
        "s_user_impact": dims["user_impact"],
        "trend": trend,
        "baseline_24h": baseline,
        "log_count_15m": int(total_logs),
    }


def cycle(cfg, loki):
    log.info("=== Scoring cycle start ===")
    for svc in cfg["services"]:
        try:
            result = score_one_service(loki, svc)
            log.info(
                "Service=%s Score=%d Trend=%s (lat=%d err=%d func=%d res=%d anom=%d usr=%d)",
                result["service"], result["total_score"], result["trend"],
                result["s_latency"], result["s_error"], result["s_functional"],
                result["s_resource"], result["s_anomaly"], result["s_user_impact"],
            )
            if cfg["scoring"].get("push_back_to_loki", True):
                loki.push_score(result)
        except Exception as e:
            log.error("Failed to score %s: %s", svc.get("name"), e, exc_info=True)
    log.info("=== Scoring cycle end ===")


def main():
    cfg_path = os.getenv("SERVICES_CONFIG", "/app/services.yaml")
    cfg = load_config(cfg_path)
    loki_url = os.getenv("LOKI_URL", cfg["loki"]["url"])
    interval = int(os.getenv("SCORING_INTERVAL_SEC", cfg["scoring"]["interval_sec"]))

    loki = LokiClient(loki_url, timeout=cfg["loki"]["query_timeout_sec"])

    log.info("Loki URL: %s", loki_url)
    log.info("Interval: %d seconds", interval)
    log.info("Services: %s", [s["name"] for s in cfg["services"]])

    cycle(cfg, loki)
    schedule.every(interval).seconds.do(cycle, cfg=cfg, loki=loki)

    while True:
        schedule.run_pending()
        time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log.info("Scoring engine stopped.")
        sys.exit(0)

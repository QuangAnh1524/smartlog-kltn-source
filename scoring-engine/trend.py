"""Phat hien xu huong suy giam (degradation trend)."""
import json
import time
import logging

log = logging.getLogger("trend")


def get_baseline(loki, service, hours=24):
    """Lay diem trung binh trong khoang baseline tu Loki (truy van score event)."""
    end_ns = int(time.time() * 1e9)
    start_ns = end_ns - hours * 3600 * int(1e9)
    q = (
        f'avg_over_time('
        f'{{service="{service}", level="SCORE"}} | json total_score | unwrap total_score | __error__="" [{hours}h])'
    )
    results = loki.query_instant(q)
    val = loki._scalar(results)
    if val is None or val <= 0:
        return None
    return int(round(val))


def get_last_n_scores(loki, service, n=3, span_min=15):
    """Lay n diem gan nhat (mac dinh 3 diem trong 15 phut)."""
    end_ns = int(time.time() * 1e9)
    start_ns = end_ns - span_min * 60 * int(1e9)
    q = f'{{service="{service}", level="SCORE"}}'
    results = loki.query_range(q, start_ns, end_ns, step="60s")
    scores = []
    for stream in results:
        for ts, line in stream.get("values", []):
            try:
                payload = json.loads(line)
                scores.append((int(ts), float(payload["total_score"])))
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                continue
    scores.sort(key=lambda x: x[0])
    return [s[1] for s in scores[-n:]]


def detect_trend(loki, service, current, baseline):
    """
    Quy tac:
      - score < 60 -> CRITICAL_ABSOLUTE
      - score < 75 -> DEGRADED_ABSOLUTE
      - 3 diem giam don dieu va deu duoi baseline-5 -> DEGRADING_TREND
      - con lai -> HEALTHY
    """
    if current < 60:
        return "CRITICAL_ABSOLUTE"
    if current < 75:
        return "DEGRADED_ABSOLUTE"

    if baseline is None:
        return "HEALTHY"

    last_3 = get_last_n_scores(loki, service, n=3)
    if len(last_3) < 3:
        return "HEALTHY"

    all_below = all(s < baseline - 5 for s in last_3 + [current])
    monotonic = last_3[0] > last_3[1] > last_3[2] >= current
    if all_below and monotonic:
        return "DEGRADING_TREND"

    return "HEALTHY"

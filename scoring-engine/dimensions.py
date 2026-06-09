"""
Tinh 6 chieu HealthScore tu Loki bang LogQL.
Cong thuc khop voi Bang 3.x trong Chuong 3.
"""
import logging

log = logging.getLogger("dim")


def _clip(x):
    return max(0, min(100, int(round(x))))


def compute_latency(loki, service, window_min, p95_baseline_ms):
    """S_lat = max(0, 100 - 50 * (p95_now / p95_baseline - 1))"""
    q = (
        f'max(quantile_over_time(0.95, '
        f'{{service="{service}"}} | json latencyms | unwrap latencyms | __error__="" [{window_min}m]))'
    )
    p95 = loki.metric(q)
    if p95 is None or p95 <= 0:
        return 100  # khong co data latency -> gia su healthy
    ratio = p95 / max(1, p95_baseline_ms)
    return _clip(100 - 50 * (ratio - 1))


def compute_error(loki, service, window_min, error_rate_max):
    """S_err = max(0, 100 - (error_rate / error_rate_max) * 100)"""
    q_err = f'sum(rate({{service="{service}", level="ERROR"}}[{window_min}m]))'
    q_all = f'sum(rate({{service="{service}"}}[{window_min}m]))'
    err = loki.metric(q_err) or 0.0
    total = loki.metric(q_all) or 0.0
    if total <= 0:
        return 100
    ratio = err / total
    return _clip(100 - (ratio / max(0.001, error_rate_max)) * 100)


def compute_functional(loki, service, window_min):
    """S_func = max(0, 100 - 5 * fallback_count)
    Dem pattern fallback / circuit_breaker / degraded."""
    q = (
        f'sum(count_over_time('
        f'{{service="{service}"}} |~ `(?i)fallback|circuit.?breaker|degraded` '
        f'[{window_min}m]))'
    )
    count = loki.metric(q) or 0.0
    return _clip(100 - 5 * count)


def compute_resource(loki, service, window_min):
    """S_res = max(0, 100 - 10 * resource_warning_count).
    Dem pattern GC pause / OOM / pool exhausted."""
    q = (
        f'sum(count_over_time('
        f'{{service="{service}"}} |~ `(?i)gc pause|oom|out of memory|pool exhausted` '
        f'[{window_min}m]))'
    )
    count = loki.metric(q) or 0.0
    return _clip(100 - 10 * count)


def compute_anomaly(loki, service, window_min):
    """S_anom: tam thoi dung ty le log volume bat thuong so voi 1h truoc.
    Khi co them logic ML, thay the function nay."""
    q_now = f'sum(count_over_time({{service="{service}"}}[{window_min}m]))'
    q_prev = (
        f'sum(count_over_time({{service="{service}"}}[{window_min}m] '
        f'offset 1h))'
    )
    now = loki.metric(q_now) or 0.0
    prev = loki.metric(q_prev) or 0.0
    if prev <= 0:
        return 100
    deviation = abs(now - prev) / prev  # ty le sai khac
    # >50% sai khac -> 0 diem
    return _clip(100 - deviation * 200)


def compute_user_impact(loki, service, window_min):
    """S_user = max(0, 100 - 500 * user_impact_ratio).
    Dem ty le log co status_code >= 500 hoac timeout/slow."""
    q_bad = (
        f'sum(count_over_time('
        f'{{service="{service}"}} |~ `(?i)timeout|slow|status.*5\\d\\d|client.*abort` '
        f'[{window_min}m]))'
    )
    q_all = f'sum(count_over_time({{service="{service}"}}[{window_min}m]))'
    bad = loki.metric(q_bad) or 0.0
    total = loki.metric(q_all) or 0.0
    if total <= 0:
        return 100
    ratio = bad / total
    return _clip(100 - 500 * ratio)


def compute_dimensions(loki, service, window_min, thresholds):
    p95_base = thresholds.get("p95_baseline_ms", 500)
    err_max = thresholds.get("error_rate_max", 0.05)
    return {
        "latency":     compute_latency(loki, service, window_min, p95_base),
        "error":       compute_error(loki, service, window_min, err_max),
        "functional":  compute_functional(loki, service, window_min),
        "resource":    compute_resource(loki, service, window_min),
        "anomaly":     compute_anomaly(loki, service, window_min),
        "user_impact": compute_user_impact(loki, service, window_min),
    }

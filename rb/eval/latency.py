"""Serial latency measurement with warmup and linear-interpolated percentiles."""

import time
from collections.abc import Callable


def percentile(values: list[float], p: float) -> float:
    """Compute percentile p in [0, 100] via adjacent-rank linear interpolation."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    pos = (len(ordered) - 1) * (p / 100.0)
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    frac = pos - lo
    return float(ordered[lo] + frac * (ordered[hi] - ordered[lo]))


def summarize_latencies(latencies_ms: list[float]) -> dict[str, float]:
    """Return P50, P95, and P99 latencies in milliseconds."""
    return {
        "p50_ms": round(percentile(latencies_ms, 50.0), 3),
        "p95_ms": round(percentile(latencies_ms, 95.0), 3),
        "p99_ms": round(percentile(latencies_ms, 99.0), 3),
    }


def measure_serial_ms[T, R](
    items: list[T],
    fn: Callable[[T], R],
    *,
    warmup_count: int = 5,
) -> tuple[list[R], list[float]]:
    """Run warmup items (unrecorded), then run all items serially and return (results, ms)."""
    for item in items[: min(warmup_count, len(items))]:
        fn(item)
    results: list[R] = []
    timings_ms: list[float] = []
    for item in items:
        t0 = time.perf_counter()
        res = fn(item)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        results.append(res)
        timings_ms.append(elapsed_ms)
    return results, timings_ms

"""Deterministic paired bootstrap significance testing with four-state verdict."""

from dataclasses import dataclass

import numpy as np

from rb.errors import ValidationError


@dataclass(frozen=True)
class BootstrapResult:
    """Paired bootstrap comparison output per PRD §2.5 / FR-E3."""

    mean_diff: float
    ci_low: float
    ci_high: float
    p_value: float
    n: int
    verdict: str


def _classify_verdict(
    mean_diff: float,
    p_value: float,
    *,
    alpha: float,
    equivalence_threshold: float,
) -> str:
    large_effect = abs(mean_diff) >= equivalence_threshold
    if p_value < alpha and large_effect:
        return "significant"
    if p_value < alpha and not large_effect:
        return "small_effect"
    if p_value >= alpha and not large_effect:
        return "equivalent"
    return "inconclusive"


def paired_bootstrap(
    scores_a: list[float],
    scores_b: list[float],
    *,
    n_resamples: int = 2000,
    seed: int = 42,
    alpha: float = 0.05,
    equivalence_threshold: float = 0.03,
) -> BootstrapResult:
    """Run paired bootstrap on (scores_a - scores_b) with fixed seed."""
    if len(scores_a) != len(scores_b):
        raise ValidationError(
            f"Paired bootstrap requires equal lengths: {len(scores_a)} != {len(scores_b)}",
            code="ERR_STATS_LENGTH_MISMATCH",
        )
    if not scores_a:
        raise ValidationError("Paired bootstrap requires non-empty arrays", code="ERR_STATS_EMPTY")

    diffs = np.asarray(scores_a, dtype=np.float64) - np.asarray(scores_b, dtype=np.float64)
    n = int(diffs.size)
    mean_diff = float(np.mean(diffs))
    rng = np.random.default_rng(seed)
    indices = rng.integers(0, n, size=(n_resamples, n))
    boot_means = diffs[indices].mean(axis=1)
    ci_low = float(np.quantile(boot_means, alpha / 2.0))
    ci_high = float(np.quantile(boot_means, 1.0 - alpha / 2.0))
    p_le = float(np.mean(boot_means <= 0.0))
    p_ge = float(np.mean(boot_means >= 0.0))
    p_value = float(min(1.0, 2.0 * min(p_le, p_ge)))
    verdict = _classify_verdict(
        mean_diff, p_value, alpha=alpha, equivalence_threshold=equivalence_threshold
    )
    return BootstrapResult(
        mean_diff=round(mean_diff, 6),
        ci_low=round(ci_low, 6),
        ci_high=round(ci_high, 6),
        p_value=round(p_value, 6),
        n=n,
        verdict=verdict,
    )

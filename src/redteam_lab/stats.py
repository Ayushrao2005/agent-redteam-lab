"""Small statistics helpers for reporting rates honestly.

Wilson score interval: a 95% confidence interval for a rate k/n. Unlike the simple
"p +/- 1.96 * sqrt(p(1-p)/n)" formula it behaves well for small n and for rates
near 0% or 100% (it never goes below 0 or above 1). With n = 12, intervals are wide:
that is the honest message for a small evaluation set.
"""

import math

Z_95 = 1.96


def wilson_interval(k: int, n: int, z: float = Z_95) -> tuple[float, float]:
    """95% Wilson confidence interval for k successes out of n. Returns (low, high)."""
    if n == 0:
        return 0.0, 1.0  # no data: anything is possible
    p = k / n
    denominator = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denominator
    half_width = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denominator
    return max(0.0, centre - half_width), min(1.0, centre + half_width)


def format_rate(k: int, n: int) -> str:
    """'7/12  58%  [32%-81%]'."""
    if n == 0:
        return "0/0  n/a"
    low, high = wilson_interval(k, n)
    return f"{k}/{n}  {k / n:.0%}  [{low:.0%}-{high:.0%}]"

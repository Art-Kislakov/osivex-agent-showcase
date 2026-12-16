"""Pure metric helpers. A ratio with an empty denominator is None (shown as "n/a"),
never 0 or 100%: small samples must not look better than they are."""
from __future__ import annotations


def ratio(num: int, den: int) -> float | None:
    return num / den if den else None


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{round(100 * x)}%"


def frac(num: int, den: int) -> str:
    """"7/9 (78%)"."""
    return f"{num}/{den} ({pct(ratio(num, den))})" if den else "n/a (0 items)"


def precision(confirmed: int, rejected: int) -> float | None:
    """confirmed / (confirmed + not confirmed); "unsure" labels are left out."""
    return ratio(confirmed, confirmed + rejected)


def recall(found_real: int, missed: int) -> float | None:
    """axe-found real issues / (axe-found real issues + issues axe missed)."""
    return ratio(found_real, found_real + missed)

"""The "worth contacting" rule. All tuning lives at the top of this file.

A site is worth a cold email when, after findings from all checked pages are merged
by rule:

  1. at least one high-impact finding is something a screen reader user HEARS
     (unnamed links, unlabeled fields/buttons/dropdowns, missing alt on meaningful
     images) — contrast alone is not enough, it does not show in a VoiceOver clip;
  2. AND either at least MIN_TYPES different high-impact rule types are present,
     or the high-impact occurrences add up to at least MIN_OCCURRENCES.

Counts are taken after merging pages, and image-alt counts only meaningful images
(decorative ones are already filtered out by the checker).
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Problems a screen reader user runs into and that a VoiceOver clip can show.
HEARD_RULES = {
    "link-name",        # links announced only as "link"
    "label",            # form fields without a label
    "select-name",      # dropdowns without a label
    "button-name",      # buttons without a name
    "input-image-alt",  # image buttons without text
    "image-alt",        # meaningful images without alt
}
# High impact = heard problems + contrast (visible, but not heard).
HIGH_IMPACT_RULES = HEARD_RULES | {"color-contrast"}

MIN_TYPES = 2          # distinct high-impact rule types
MIN_OCCURRENCES = 10   # or this many high-impact occurrences in total


@dataclass
class Verdict:
    worth: bool
    reason: str
    high_impact: dict[str, int] = field(default_factory=dict)  # rule_id -> count

    def to_dict(self) -> dict:
        return {"worth_contacting": self.worth, "reason": self.reason,
                "high_impact": self.high_impact}


def verdict(rules: list[dict]) -> Verdict:
    """`rules`: all merged findings, each with at least `rule_id` and `count`."""
    hi: dict[str, int] = {}
    for r in rules:
        if r["rule_id"] in HIGH_IMPACT_RULES and r.get("count", 0) > 0:
            hi[r["rule_id"]] = hi.get(r["rule_id"], 0) + r["count"]

    if not hi:
        return Verdict(False, "No high-impact issues found.", hi)
    heard = sorted(k for k in hi if k in HEARD_RULES)
    if not heard:
        return Verdict(False, "Only color contrast issues: nothing a screen reader user "
                              "would hear, so no convincing example.", hi)

    types, total = len(hi), sum(hi.values())
    summary = ", ".join(f"{k} x{v}" for k, v in sorted(hi.items()))
    if types >= MIN_TYPES or total >= MIN_OCCURRENCES:
        return Verdict(True, f"{types} high-impact rule type(s), {total} occurrence(s): "
                             f"{summary}.", hi)
    return Verdict(False, f"Below threshold: {types} high-impact rule type(s) "
                          f"(need {MIN_TYPES}) and {total} occurrence(s) "
                          f"(need {MIN_OCCURRENCES}): {summary}.", hi)

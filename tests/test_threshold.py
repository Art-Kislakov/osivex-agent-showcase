"""Threshold tests: the "worth contacting" rule on plain finding dicts."""
from osivex import threshold as t


def r(rule, count):
    return {"rule_id": rule, "count": count}


def test_two_heard_types_pass():
    v = t.verdict([r("link-name", 1), r("label", 1)])
    assert v.worth and "link-name x1" in v.reason


def test_one_heard_type_plus_contrast_passes():
    assert t.verdict([r("link-name", 1), r("color-contrast", 1)]).worth


def test_one_type_needs_ten_occurrences():
    assert not t.verdict([r("link-name", 9)]).worth
    assert t.verdict([r("link-name", 10)]).worth


def test_occurrences_counted_after_merging_duplicates():
    # Same rule reported twice (e.g. before merging) still counts as one type.
    v = t.verdict([r("label", 6), r("label", 4)])
    assert v.worth and v.high_impact == {"label": 10}


def test_contrast_only_never_passes():
    v = t.verdict([r("color-contrast", 50)])
    assert not v.worth and "contrast" in v.reason


def test_low_impact_rules_ignored():
    v = t.verdict([r("html-has-lang", 1), r("heading-order", 20), r("link-name", 1)])
    assert not v.worth and v.high_impact == {"link-name": 1}


def test_decorative_only_images_ignored():
    v = t.verdict([r("image-alt", 0), r("link-name", 1)])
    assert not v.worth and "image-alt" not in v.high_impact


def test_nothing_found():
    v = t.verdict([])
    assert not v.worth and v.reason.startswith("No high-impact")


def test_rule_is_tunable(monkeypatch):
    monkeypatch.setattr(t, "MIN_OCCURRENCES", 3)
    assert t.verdict([r("link-name", 3)]).worth

"""Ranking tests. Stubbed axe results only: no browser, no network."""
from osivex.checker import _is_decorative, pick_top


def node(html, target="x"):
    return {"html": html, "target": [target]}


def v(rule, impact, nodes, tags=("wcag2a", "wcag412")):
    return {"id": rule, "impact": impact, "help": rule, "helpUrl": "", "tags": list(tags),
            "nodes": nodes}


DECOR = [node('<img src="./img/border_top.gif" height="10px">'),
         node('<img src="./img/blank_5x5.gif" width="20px" height="5px">'),
         node('<img src="./img/marker2_w.gif" width="78px" height="1px">')]


def test_decorative_by_name_size_and_repeat():
    assert _is_decorative('<img src="spacer.gif">', {})
    assert _is_decorative('<img src="a.gif" width="1" height="30">', {})
    assert _is_decorative('<img src="x.gif" width="23" height="24">', {"x.gif": 3})
    assert not _is_decorative('<img src="teaser.jpg" width="150" height="106">', {})
    assert not _is_decorative('<img src="nav_home.gif" width="88" height="27">', {"nav_home.gif": 1})


def test_links_beat_critical_images():
    viol = [
        v("image-alt", "critical", DECOR + [node('<img src="logo.png" width="200" height="80">')]),
        v("link-name", "serious", [node("<a href='/'><img src='h.gif'></a>")]),
    ]
    assert [f.rule_id for f in pick_top(viol)] == ["link-name", "image-alt"]


def test_priority_order_links_fields_contrast():
    viol = [
        v("color-contrast", "serious", [node("<b>x</b>")]),
        v("html-has-lang", "serious", [node("<html>")]),
        v("select-name", "critical", [node("<select>")]),
        v("link-name", "serious", [node("<a>")]),
    ]
    assert [f.rule_id for f in pick_top(viol)] == ["link-name", "select-name", "color-contrast"]


def test_decorative_images_not_counted_or_used_as_examples():
    real = node('<img src="teaser.jpg" width="150" height="106">', "img.teaser")
    f = pick_top([v("image-alt", "critical", DECOR + [real])])[0]
    assert f.count == 1
    assert f.decorative_skipped == 3
    assert [e["selector"] for e in f.examples] == ["img.teaser"]


def test_all_decorative_images_go_last():
    viol = [v("image-alt", "critical", DECOR), v("html-has-lang", "serious", [node("<html>")])]
    assert [f.rule_id for f in pick_top(viol)] == ["html-has-lang", "image-alt"]


def test_impact_breaks_ties_then_count():
    viol = [
        v("label", "serious", [node("<input>")] * 5),
        v("button-name", "critical", [node("<button>")]),
        v("select-name", "critical", [node("<select>")] * 2),
    ]
    assert [f.rule_id for f in pick_top(viol)] == ["select-name", "button-name", "label"]


def test_wcag_refs_parsed():
    f = pick_top([v("link-name", "serious", [node("<a>")], tags=("wcag2a", "wcag244", "wcag412"))])[0]
    assert f.wcag == ["2.4.4", "4.1.2"]


# ---- Stage 1b: several pages -------------------------------------------------

from osivex.checker import PageResult, merge_violations, summarize  # noqa: E402

HOME = "https://x.gov/"
PAY = "https://x.gov/pay"


def test_merge_keeps_one_entry_per_rule_with_pages():
    merged = merge_violations([
        (HOME, [v("link-name", "serious", [node("<a id=1>", "#a1")])]),
        (PAY, [v("link-name", "critical", [node("<a id=2>", "#a2")]),
               v("label", "critical", [node("<input>", "#q")])]),
    ])
    assert [m["id"] for m in merged] == ["link-name", "label"]
    link = merged[0]
    assert link["impact"] == "critical"
    assert [n["page"] for n in link["nodes"]] == [HOME, PAY]


def test_same_template_element_counted_once():
    footer = node("<a href='/fb'><svg></svg></a>", "footer > a")
    merged = merge_violations([(HOME, [v("link-name", "serious", [footer])]),
                               (PAY, [v("link-name", "serious", [footer])])])
    f = pick_top(merged)[0]
    assert f.count == 1
    assert f.pages == [HOME, PAY]
    assert f.examples[0]["page"] == HOME


def test_finding_records_its_page():
    merged = merge_violations([(HOME, []), (PAY, [v("label", "critical", [node("<input>", "#q")])])])
    f = pick_top(merged)[0]
    assert f.page == PAY and f.to_dict()["page"] == PAY
    assert f.examples[0] == {"selector": "#q", "html": "<input>", "page": PAY}


def test_summarize_counts_after_merge_and_applies_threshold():
    links = [node(f"<a id={i}>", f"#a{i}") for i in range(5)]
    pages = [PageResult(HOME, HOME, "Home", 1), PageResult(PAY, PAY, "Pay", 1)]
    r = summarize(HOME, HOME, "Home", pages, [
        (HOME, [v("link-name", "serious", links)]),
        (PAY, [v("link-name", "serious", links + [node("<a id=9>", "#a9")])]),
    ])
    assert r.all_rules[0]["count"] == 6
    assert r.verdict["worth_contacting"] is False  # one type, 6 < 10
    d = r.to_dict()
    assert d["pages"][1]["title"] == "Pay" and d["findings"][0]["page"] == HOME


def test_summarize_ranks_all_rules_but_keeps_top_three():
    viol = [v(rule, "serious", [node("<x>")]) for rule in
            ("heading-order", "list", "link-name", "label", "color-contrast")]
    r = summarize(HOME, HOME, "", [], [(HOME, viol)])
    assert len(r.findings) == 3 and len(r.all_rules) == 5
    assert r.verdict["worth_contacting"] is True

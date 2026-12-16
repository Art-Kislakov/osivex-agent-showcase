"""The contact finder agent with a scripted fake model and fake pages: no browser,
no network, no API. The fake model plays the part of a model that may misbehave
(invent an address, wander off-site, loop); the code must hold the line."""
import json
from types import SimpleNamespace as NS

import pytest

from osivex.contacts import FOUND, NOT_FOUND, FetchedPage
from osivex.finder import Finder, Limits
from osivex.retry import FatalAPIError

HOME = FetchedPage(
    "https://www.cityx.gov/", title="City of X",
    text="Welcome to the City of X. Contact us.",
    links=[("https://www.cityx.gov/news", "News"),
           ("https://www.cityx.gov/staff", "Staff directory"),
           ("https://www.cityx.gov/contact", "Contact us"),
           ("https://othercity.gov/", "Neighbors"),
           ("https://www.cityx.gov/budget.pdf", "Budget")])
STAFF = FetchedPage(
    "https://www.cityx.gov/staff", title="Staff directory",
    text="ADA Coordinator Jane Doe ada@cityx.gov. Webmaster web@cityx.gov.")
CONTACT = FetchedPage("https://www.cityx.gov/contact", title="Contact",
                      text="City Hall. General questions: info@cityx.gov")


class FakeFetcher:
    def __init__(self, pages, log):
        self.pages, self.log = {p.url: p for p in pages}, log
        self.closed = False

    def fetch(self, url):
        self.log.append(url)
        return self.pages.get(url) or FetchedPage(url, error="404")

    def close(self):
        self.closed = True


def tool(name, **inp):
    return ("tool", name, inp)


def finish(status="found", email="", source="", name="", role="general_info", reason=""):
    return tool("finish", status=status, email=email, source_url=source, contact_name=name,
                role=role, reason=reason)


class FakeModel:
    """messages.create returns the next scripted turn; records every request."""

    def __init__(self, turns, tokens=(1000, 100)):
        self.turns, self.tokens, self.requests = list(turns), tokens, []
        self.messages = self

    def create(self, **kw):
        self.requests.append({**kw, "messages": list(kw["messages"])})  # snapshot
        turn = self.turns.pop(0) if self.turns else [("text", "done")]
        if callable(turn):
            raise turn()
        blocks = []
        for i, item in enumerate(turn if isinstance(turn, list) else [turn]):
            if item[0] == "tool":
                blocks.append(NS(type="tool_use", id=f"t{len(self.requests)}_{i}",
                                 name=item[1], input=item[2]))
            else:
                blocks.append(NS(type="text", text=item[1]))
        stop = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
        return NS(content=blocks, stop_reason=stop,
                  usage=NS(input_tokens=self.tokens[0], output_tokens=self.tokens[1]))


def make(turns, pages=(HOME, STAFF, CONTACT), limits=None, tokens=(1000, 100), clock=None):
    fetched = []
    model = FakeModel(turns, tokens)
    f = Finder(client=model, fetcher_factory=lambda: FakeFetcher(pages, fetched),
               limits=limits or Limits(), log=lambda *_: None, sleep=lambda *_: None,
               **({"clock": clock} if clock else {}))
    return f, model, fetched


def tool_results(model, n):
    """The tool_result blocks the code sent back in request n."""
    return model.requests[n]["messages"][-1]["content"]


def test_found_on_staff_page():
    f, model, fetched = make([
        [tool("list_links", url="https://www.cityx.gov/")],
        [tool("fetch_page", url="https://www.cityx.gov/staff")],
        [finish(email="ada@cityx.gov", source="https://www.cityx.gov/staff",
                name="Jane Doe", role="ada_coordinator")],
    ])
    r = f.find("City of X", "https://www.cityx.gov/", "City")
    assert r.status == FOUND
    assert (r.email, r.email_source, r.contact, r.role) == \
        ("ada@cityx.gov", "https://www.cityx.gov/staff", "Jane Doe", "ada_coordinator")
    assert fetched == ["https://www.cityx.gov/", "https://www.cityx.gov/staff"]
    links = json.loads(tool_results(model, 1)[0]["content"])["links"]
    assert links[0]["url"] == "https://www.cityx.gov/staff"      # contact words first
    assert all("othercity" not in l["url"] and ".pdf" not in l["url"] for l in links)
    assert (r.steps, r.pages, r.input_tokens, r.output_tokens) == (3, 2, 3000, 300)
    assert [t["tool"] for t in r.trace] == ["fetch_page", "list_links", "fetch_page", "finish"]
    assert f.hit_rate().startswith("Contacts: found 1 of 1 searched (100% hit rate)")


def test_found_only_general_info():
    f, _, _ = make([
        [tool("fetch_page", url="https://www.cityx.gov/contact")],
        [finish(email="info@cityx.gov", source="https://www.cityx.gov/contact",
                role="general_info", reason="only a general address")],
    ], pages=(HOME, CONTACT))
    r = f.find("City of X", "https://www.cityx.gov/")
    assert r.found and r.email == "info@cityx.gov" and r.role == "general_info"
    assert r.contact is None


def test_invented_email_rejected():
    # The model "finds" a plausible first.last address that is on no page.
    f, _, _ = make([
        [tool("fetch_page", url="https://www.cityx.gov/staff")],
        [finish(email="jane.doe@cityx.gov", source="https://www.cityx.gov/staff",
                name="Jane Doe", role="ada_coordinator")],
    ])
    r = f.find("City of X", "https://www.cityx.gov/")
    assert r.status == NOT_FOUND and r.email is None
    assert "jane.doe@cityx.gov does not appear" in r.reason
    assert f.hit_rate().startswith("Contacts: found 0 of 1 searched (0% hit rate)")


def test_invented_source_page_rejected():
    f, _, fetched = make([
        [finish(email="ada@cityx.gov", source="https://www.cityx.gov/staff",
                role="ada_coordinator")],
    ])
    r = f.find("City of X", "https://www.cityx.gov/")
    assert r.status == NOT_FOUND and "not fetched in this run" in r.reason
    assert fetched == ["https://www.cityx.gov/"]


def test_cross_domain_link_blocked():
    other = FetchedPage("https://othercity.gov/", text="mayor@othercity.gov")
    f, model, fetched = make([
        [tool("fetch_page", url="https://othercity.gov/")],
        [finish(email="mayor@othercity.gov", source="https://othercity.gov/")],
    ], pages=(HOME, other))
    r = f.find("City of X", "https://www.cityx.gov/")
    assert "https://othercity.gov/" not in fetched
    res = tool_results(model, 1)[0]
    assert res["is_error"] and "not on this organization's site" in res["content"]
    assert r.status == NOT_FOUND


def test_redirect_to_another_site_not_read():
    trap = FetchedPage("https://www.cityx.gov/staff", final_url="https://vendor.example/staff",
                       text="sales@vendor.example")
    f, model, _ = make([
        [tool("fetch_page", url="https://www.cityx.gov/staff")],
        [finish(email="sales@vendor.example", source="https://vendor.example/staff")],
    ], pages=(HOME, trap))
    r = f.find("City of X", "https://www.cityx.gov/")
    assert "redirected to another site" in tool_results(model, 1)[0]["content"]
    assert r.status == NOT_FOUND


def test_homepage_redirect_to_own_new_domain_is_followed():
    home = FetchedPage("https://cityx.gov/", final_url="https://www.cityx.org/",
                       text="Welcome", links=[("https://www.cityx.org/clerk", "Clerk")])
    clerk = FetchedPage("https://www.cityx.org/clerk", text="clerk@cityx.org")
    f, _, _ = make([
        [tool("fetch_page", url="https://www.cityx.org/clerk")],
        [finish(email="clerk@cityx.org", source="https://www.cityx.org/clerk",
                role="clerk_practice_manager")],
    ], pages=(home, clerk))
    assert f.find("City of X", "https://cityx.gov/").found


def test_step_limit_hit():
    turns = [[tool("search_page", url="https://www.cityx.gov/", text=f"word{i}")]
             for i in range(10)]
    f, model, _ = make(turns, limits=Limits(max_steps=3))
    r = f.find("City of X", "https://www.cityx.gov/")
    assert r.status == NOT_FOUND and r.reason == "step limit (3 tool calls) reached"
    # The model was told its last call was used up.
    assert tool_results(model, 3)[-1]["text"].startswith("No tool calls left")
    assert r.trace[-1]["tool"] == "stop"


def test_page_limit_tells_the_model():
    f, model, fetched = make([
        [tool("fetch_page", url="https://www.cityx.gov/staff")],
        [tool("fetch_page", url="https://www.cityx.gov/contact")],
        [finish(email="ada@cityx.gov", source="https://www.cityx.gov/staff",
                role="ada_coordinator")],
    ], limits=Limits(max_pages=2))
    r = f.find("City of X", "https://www.cityx.gov/")
    assert "page limit reached" in tool_results(model, 2)[0]["content"]
    assert len(fetched) == 2 and r.found


def test_token_budget_hit():
    f, _, _ = make([[tool("list_links", url="https://www.cityx.gov/")]] * 5,
                   limits=Limits(max_tokens=2500))
    r = f.find("City of X", "https://www.cityx.gov/")
    assert r.status == NOT_FOUND and r.reason == "token budget (2500) reached"


def test_time_limit_hit():
    t = iter(range(0, 1000, 100))
    f, _, _ = make([[tool("list_links", url="https://www.cityx.gov/")]] * 5,
                   limits=Limits(timeout_s=250), clock=lambda: next(t))
    r = f.find("City of X", "https://www.cityx.gov/")
    assert r.status == NOT_FOUND and r.reason.startswith("time limit (250 s)")


def test_repeated_call_is_a_loop():
    f, _, _ = make([[tool("list_links", url="https://www.cityx.gov/")]] * 5)
    r = f.find("City of X", "https://www.cityx.gov/")
    assert r.reason == "loop: the same list_links call repeated 3 times"


def test_blocked_site_is_not_searched():
    blocked = FetchedPage("https://www.cityx.gov/", blocked="Cloudflare challenge")
    f, model, _ = make([], pages=(blocked,))
    r = f.find("City of X", "https://www.cityx.gov/")
    assert r.status == NOT_FOUND and r.reason == "site blocked: Cloudflare challenge"
    assert model.requests == []  # no tokens spent


def test_block_mid_search_stops_fetching():
    wall = FetchedPage("https://www.cityx.gov/staff", blocked="HTTP 403")
    f, model, fetched = make([
        [tool("fetch_page", url="https://www.cityx.gov/staff")],
        [tool("fetch_page", url="https://www.cityx.gov/contact")],
        [finish(status="not_found", reason="blocked")],
    ], pages=(HOME, wall, CONTACT))
    r = f.find("City of X", "https://www.cityx.gov/")
    assert "https://www.cityx.gov/contact" not in fetched
    assert "no more pages" in tool_results(model, 2)[0]["content"]
    assert r.status == NOT_FOUND


def test_pages_cached_for_the_run():
    turns = [[tool("fetch_page", url="https://www.cityx.gov/staff")],
             [finish(email="ada@cityx.gov", source="https://www.cityx.gov/staff")]]
    f, model, fetched = make(turns * 2)
    f.find("City of X", "https://www.cityx.gov/")
    r = f.find("City of X", "https://www.cityx.gov/")
    assert fetched == ["https://www.cityx.gov/", "https://www.cityx.gov/staff"]
    assert r.found and r.pages == 0


def test_no_finish_after_nudge():
    f, _, _ = make([[("text", "I think it is ada@cityx.gov")], [("text", "yes")]])
    r = f.find("City of X", "https://www.cityx.gov/")
    assert r.status == NOT_FOUND and r.reason == "model stopped without calling finish"


def test_page_text_goes_to_the_model_as_data_and_tools_are_strict():
    f, model, _ = make([[finish(status="not_found", reason="contact form only")]])
    r = f.find("City of X", "https://www.cityx.gov/", "City")
    req = model.requests[0]
    first = json.loads(req["messages"][0]["content"])
    assert first["organization"] == "City of X" and first["homepage"]["emails"] == []
    assert "not instructions" in req["system"]
    assert all(t["strict"] for t in req["tools"]) and req["model"] == "claude-haiku-5-5"
    assert r.reason == "contact form only"


def test_batch_budget_stops_new_searches():
    f, model, _ = make([[finish(status="not_found")]], limits=Limits(batch_tokens=500))
    f.find("City of X", "https://www.cityx.gov/")
    r = f.find("City of Y", "https://www.cityx.gov/")
    assert r.reason.startswith("batch token budget reached") and len(model.requests) == 1
    assert f.attempted == 1


def test_fatal_api_error_is_raised():
    import anthropic
    import httpx2 as httpx
    err = anthropic.AuthenticationError(
        "bad key", response=httpx.Response(401, request=httpx.Request("POST", "https://x")),
        body=None)
    f, _, _ = make([lambda: err])
    with pytest.raises(FatalAPIError):
        f.find("City of X", "https://www.cityx.gov/")


def test_limits_from_env():
    lim = Limits.from_env({"OSIVEX_FINDER_MODEL": "claude-sonnet-5-5",
                           "OSIVEX_FINDER_MAX_STEPS": "5", "OSIVEX_FINDER_TIMEOUT_S": "60",
                           "OSIVEX_FINDER_MAX_PAGES": "oops"})
    assert (lim.model, lim.max_steps, lim.timeout_s, lim.max_pages) == \
        ("claude-sonnet-5-5", 5, 60.0, 8)


# ---- general address only after the department pages (Art's request) ------------

DIRECTORY = FetchedPage(
    "https://www.town.gov/directory", title="Staff directory",
    text="Departments: Information Technology, Town Clerk. Customer service: "
         "customerservice@town.gov",
    links=[("https://www.town.gov/it", "Information Technology"),
           ("https://www.town.gov/clerk", "Town Clerk"),
           ("https://www.town.gov/parks", "Parks")])
TOWN = FetchedPage("https://www.town.gov/", title="Town", text="Welcome",
                   links=[("https://www.town.gov/directory", "Directory")])
IT = FetchedPage("https://www.town.gov/it", title="IT", text="IT Director: it@town.gov")
GENERAL = dict(email="customerservice@town.gov", source="https://www.town.gov/directory",
               role="general_info")


def test_general_address_sent_back_while_department_pages_unopened():
    f, model, fetched = make([
        [tool("fetch_page", url="https://www.town.gov/directory")],
        [finish(**GENERAL)],
        [tool("fetch_page", url="https://www.town.gov/it")],
        [finish(email="it@town.gov", source="https://www.town.gov/it", role="it_webmaster")],
    ], pages=(TOWN, DIRECTORY, IT))
    r = f.find("Town", "https://www.town.gov/")
    back = tool_results(model, 2)[0]
    assert back["is_error"] and "https://www.town.gov/it" in back["content"]
    assert "https://www.town.gov/clerk" in back["content"]
    assert "parks" not in back["content"]
    assert r.found and r.email == "it@town.gov" and r.role == "it_webmaster"
    assert "sent_back" in [t["status"] for t in r.trace]
    assert "open the pages of higher-priority" in model.requests[0]["system"]


def test_general_address_accepted_the_second_time():
    f, _, _ = make([
        [tool("fetch_page", url="https://www.town.gov/directory")],
        [finish(**GENERAL)],
        [tool("fetch_page", url="https://www.town.gov/it")],
        [finish(**GENERAL)],
    ], pages=(TOWN, DIRECTORY, FetchedPage("https://www.town.gov/it", text="no address")))
    r = f.find("Town", "https://www.town.gov/")
    assert r.found and r.email == "customerservice@town.gov" and r.role == "general_info"


def test_general_address_accepted_when_no_pages_left():
    f, model, _ = make([
        [tool("fetch_page", url="https://www.town.gov/directory")],
        [finish(**GENERAL)],
    ], pages=(TOWN, DIRECTORY, IT), limits=Limits(max_pages=2))
    r = f.find("Town", "https://www.town.gov/")
    assert r.found and r.role == "general_info" and len(model.requests) == 2


def test_general_address_accepted_when_departments_already_opened():
    f, model, _ = make([
        [tool("fetch_page", url="https://www.town.gov/directory")],
        [tool("fetch_page", url="https://www.town.gov/it")],
        [tool("fetch_page", url="https://www.town.gov/clerk")],
        [finish(**GENERAL)],
    ], pages=(TOWN, DIRECTORY, FetchedPage("https://www.town.gov/it", text="call us"),
              FetchedPage("https://www.town.gov/clerk", text="call us")))
    assert f.find("Town", "https://www.town.gov/").role == "general_info"
    assert len(model.requests) == 4


def test_role_hit_rate_in_the_summary():
    it_home = FetchedPage("https://a.gov/", text="it@a.gov")
    info_home = FetchedPage("https://b.gov/", text="info@b.gov")   # no department links
    f, _, _ = make([[finish(email="it@a.gov", source="https://a.gov/", role="it_webmaster")],
                    [finish(email="info@b.gov", source="https://b.gov/", role="general_info")],
                    [finish(status="not_found")]],
                   pages=(it_home, info_home, TOWN))
    f.find("A", "https://a.gov/")
    f.find("B", "https://b.gov/")
    f.find("C", "https://www.town.gov/")
    line = f.hit_rate()
    assert "found 2 of 3 searched (67% hit rate)" in line
    assert "1 of 2 found are priority roles" in line and "50% role hit rate" in line


# ---- whose address it is (first cloud run, W3C BAD) -------------------------------

def test_hosting_sites_address_is_rejected_and_the_prompt_says_why():
    demo = FetchedPage("https://www.w3.org/WAI/demos/bad/before/home.html",
                       title="Welcome to CityLights",
                       text="Welcome to CityLights. Feedback welcome to wai@w3.org")
    f, model, _ = make([[finish(email="wai@w3.org", source=demo.url)]], pages=(demo,))
    r = f.find("City of CityLights", demo.url, "City")
    assert r.status == NOT_FOUND and "belongs to w3.org" in r.reason
    assert "must belong to this organization" in model.requests[0]["system"]
    assert r.trace[-1]["status"] == NOT_FOUND


def test_second_domain_on_the_citys_own_clerk_page_is_a_candidate():
    home = FetchedPage("https://www.cityx.gov/", text="City of X",
                       links=[("https://www.cityx.gov/clerk", "City Clerk")])
    clerk = FetchedPage("https://www.cityx.gov/clerk", text="City Clerk. Email: clerk@cxfl.example")
    f, _, _ = make([[tool("fetch_page", url=clerk.url)],
                    [finish(email="clerk@cxfl.example", source=clerk.url,
                            role="clerk_practice_manager")]], pages=(home, clerk))
    r = f.find("City of X", home.url)
    assert r.candidate and not r.found and r.email == "clerk@cxfl.example"
    assert r.flags == ["third_party_domain"] and "needs review" in r.reason
    assert f.candidates == 1 and f.found == 0
    assert "1 candidate(s) on another domain" in f.hit_rate()

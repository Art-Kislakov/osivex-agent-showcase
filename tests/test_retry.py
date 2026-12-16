"""Claude API retry policy. Fake errors and a fake sleep: no network, no API, no waiting."""
import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from osivex import retry
from osivex import writer as w
from tests.test_writer import CHECK, GOOD_BODY

REQ = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def api_error(status, headers=None):
    cls = {400: anthropic.BadRequestError, 401: anthropic.AuthenticationError,
           429: anthropic.RateLimitError, 500: anthropic.InternalServerError,
           529: anthropic.InternalServerError}[status]
    return cls(f"error {status}", response=httpx2.Response(status, request=REQ,
                                                           headers=headers or {}), body=None)


class FlakyClient:
    """Raises the given errors in order, then returns a good draft."""

    def __init__(self, *errors):
        self.errors = list(errors)
        self.calls = 0
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return SimpleNamespace(content=[SimpleNamespace(
            type="text", text=json.dumps({"subject": "s", "body": GOOD_BODY}))])


def write(client, sleeps):
    return w.write("City of X", "Direct", "City", CHECK, client=client, population="50k+",
                   sleep=sleeps.append, log=lambda *_: None)


def test_api_500_then_success():
    sleeps, c = [], FlakyClient(api_error(500))
    d = write(c, sleeps)
    assert d.body == GOOD_BODY and c.calls == 2 and sleeps == [2.0]


def test_backoff_is_exponential_for_429_529_and_timeouts():
    sleeps = []
    c = FlakyClient(api_error(429), api_error(529), anthropic.APITimeoutError(request=REQ))
    write(c, sleeps)
    assert c.calls == 4 and sleeps == [2.0, 4.0, 8.0]


def test_retry_after_header_is_honoured_and_capped():
    sleeps = []
    write(FlakyClient(api_error(429, {"retry-after": "5"}),
                      api_error(429, {"retry-after": "600"})), sleeps)
    assert sleeps == [5.0, retry.MAX_DELAY]


def test_gives_up_after_three_retries():
    sleeps, c = [], FlakyClient(*[api_error(500)] * 4)
    with pytest.raises(retry.RetriesExhausted, match="after 3 retries"):
        write(c, sleeps)
    assert c.calls == 4 and len(sleeps) == 3


@pytest.mark.parametrize("status,hint", [(401, "ANTHROPIC_API_KEY"), (400, "invalid")])
def test_401_and_400_are_never_retried(status, hint):
    sleeps, c = [], FlakyClient(api_error(status))
    with pytest.raises(retry.FatalAPIError, match=hint) as exc:
        write(c, sleeps)
    assert exc.value.status == status
    assert c.calls == 1 and sleeps == []

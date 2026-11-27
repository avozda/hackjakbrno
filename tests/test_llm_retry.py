"""Gemini 429 handling in app.llm: per-minute limits are waited out, daily quotas fail fast. No API calls."""

import pytest

from app import llm


class FakeGeminiError(Exception):
    """Stands in for the langchain-wrapped API error; the retry logic only reads its text."""


DAILY = (
    "Error embedding content (RESOURCE_EXHAUSTED): 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, "
    "'message': 'You exceeded your current quota...\\n* Quota exceeded for metric: "
    "generativelanguage.googleapis.com/embed_content_free_tier_requests, limit: 1000, model: gemini-embedding-2, "
    "description: Embed content requests per day limit exceeded on Free Tier.\\nPlease retry in 13h8.271860776s.', "
    "'status': 'RESOURCE_EXHAUSTED', 'details': [{'quotaId': 'EmbedContentRequestsPerDayPerProjectPerModel-FreeTier'}, "
    "{'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '46808s'}]}}"
)
MINUTE = (
    "429 RESOURCE_EXHAUSTED. Please retry in 54.1s. 'quotaId': 'EmbedContentRequestsPerMinutePerProjectPerModel-FreeTier' "
    "{'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '54s'}"
)


def flaky(errors):
    calls = []

    def fn():
        calls.append(1)
        if errors:
            raise FakeGeminiError(errors.pop(0))
        return "ok"

    return fn, calls


@pytest.fixture
def sleeps(monkeypatch):
    s: list[float] = []
    monkeypatch.setattr(llm.time, "sleep", s.append)
    return s


@pytest.mark.parametrize(
    "msg, expected",
    [
        (DAILY, 46808.0),
        (MINUTE, 54.0),
        ("Please retry in 13h8.5s.", 13 * 3600 + 8.5),
        ("Please retry in 2m5.5s.", 125.5),
        ("Please retry in 54.1s.", 54.1),
        ("Please retry in 300ms.", None),
        ("no hint here", None),
    ],
)
def test_retry_delay(msg, expected):
    got = llm._retry_delay(msg)
    assert got == pytest.approx(expected) if expected is not None else got is None


def test_daily_quota_fails_fast(sleeps):
    fn, calls = flaky([DAILY])
    with pytest.raises(RuntimeError, match=r"quota exhausted \(resets in ~13.0 h\)"):
        llm._with_rate_limit_retry(fn)
    assert len(calls) == 1 and sleeps == []


def test_long_delay_without_perday_fails_fast(sleeps):
    fn, calls = flaky(["429 RESOURCE_EXHAUSTED. Please retry in 1h2m3s."])
    with pytest.raises(RuntimeError):
        llm._with_rate_limit_retry(fn)
    assert len(calls) == 1 and sleeps == []


def test_per_minute_waits_then_succeeds(sleeps):
    fn, calls = flaky([MINUTE, MINUTE])
    assert llm._with_rate_limit_retry(fn) == "ok"
    assert len(calls) == 3 and sleeps == [55.0, 55.0]


def test_no_hint_exponential_backoff(sleeps):
    fn, _ = flaky(["429 RESOURCE_EXHAUSTED"] * 2)
    assert llm._with_rate_limit_retry(fn) == "ok"
    assert sleeps == [5, 10]


def test_other_errors_raise_unchanged(sleeps):
    fn, calls = flaky(["400 INVALID_ARGUMENT"])
    with pytest.raises(Exception, match="INVALID_ARGUMENT"):
        llm._with_rate_limit_retry(fn)
    assert len(calls) == 1 and sleeps == []


def test_gives_up_after_attempts(sleeps):
    fn, calls = flaky([MINUTE] * 3)
    with pytest.raises(Exception, match="RESOURCE_EXHAUSTED"):
        llm._with_rate_limit_retry(fn, attempts=3)
    assert len(calls) == 3 and len(sleeps) == 2

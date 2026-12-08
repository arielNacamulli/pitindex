"""The live sources adapter, with HTTP replaced at the requests boundary (unit, offline)."""

from __future__ import annotations

import pytest
import requests

from pitindex._build import LiveSources
from pitindex._build import _sources as sources_module


class _Response:
    def __init__(self, payload=None, text: str = "", status: int = 200):
        self._payload, self.text, self.status_code = payload, text, status

    def json(self):
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")


@pytest.fixture
def http(monkeypatch):
    """Route requests.get through ``routes``: url -> response, or a callable(params) -> response."""
    routes: dict = {}
    calls: list[tuple[str, dict | None]] = []

    def get(url, params=None, headers=None, timeout=None):
        calls.append((url, params))
        route = routes[url]
        if isinstance(route, Exception):
            raise route
        return route(params) if callable(route) else route

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(sources_module, "_REVISION_PAUSE_S", 0)
    return routes, calls


def test_revisions_follow_the_continuation(http):
    routes, calls = http

    def api(params):
        if "rvcontinue" not in params:
            return _Response(
                {
                    "query": {"pages": [{"revisions": [{"revid": 1, "timestamp": "t1"}]}]},
                    "continue": {"rvcontinue": "2", "continue": "||"},
                }
            )
        return _Response({"query": {"pages": [{"revisions": [{"revid": 2, "timestamp": "t2"}]}]}})

    routes[sources_module.WIKI_API] = api
    assert LiveSources().revisions("List of S&P 400 companies") == [(1, "t1"), (2, "t2")]
    assert calls[1][1]["rvcontinue"] == "2"


def test_a_revision_the_wiki_cannot_render_is_none(http):
    routes, _ = http
    routes[sources_module.WIKI_API] = lambda p: (
        _Response({"error": {"code": "nosuchrevid"}})
        if p["oldid"] == 7
        else _Response({"parse": {"text": {"*": "<table/>"}}})
    )
    live = LiveSources()
    assert live.revision_html(7) is None
    assert live.revision_html(8) == "<table/>"


def test_sec_ticker_map_is_normalized_and_fetched_once(http):
    routes, calls = http
    rows = {str(i): {"ticker": f"T{i}", "cik_str": i} for i in range(5000)}
    rows["x"] = {"ticker": "BRK-B", "cik_str": 1067983}
    routes[sources_module.SEC_TICKERS_URL] = _Response(rows)
    live = LiveSources()
    assert live.sec_ticker_map()["BRK.B"] == "0001067983"
    live.sec_ticker_map()
    assert len(calls) == 1  # shared by every index of the build


def test_a_truncated_sec_ticker_map_is_refused(http):
    routes, _ = http
    routes[sources_module.SEC_TICKERS_URL] = _Response({"0": {"ticker": "AAPL", "cik_str": 320193}})
    with pytest.raises(RuntimeError, match="suspiciously small"):
        LiveSources().sec_ticker_map()


def test_sec_confirms_is_unknown_when_the_sec_is_unreachable(http):
    routes, _ = http
    url = sources_module.SEC_SUBMISSIONS_URL.format(cik="0000000042")
    routes[url] = _Response({"tickers": ["NE"]})
    assert LiveSources().sec_confirms("42", "NE") is True
    assert LiveSources().sec_confirms("42", "WEN") is False
    routes[url] = requests.ConnectionError("down")
    assert LiveSources().sec_confirms("42", "NE") is None


def test_seed_csv_downloads_the_latest_historical_components_file(http):
    routes, _ = http
    routes[f"https://api.github.com/repos/{sources_module.GITHUB_REPO}/contents"] = _Response(
        [
            {
                "type": "file",
                "name": "S&P 500 Historical Components & Changes(01-17-2019).csv",
                "download_url": "old",
            },
            {
                "type": "file",
                "name": "S&P 500 Historical Components & Changes(03-10-2025).csv",
                "download_url": "new",
            },
            {"type": "file", "name": "README.md", "download_url": "readme"},
        ]
    )
    routes["new"] = _Response(text="date,tickers\n")
    assert LiveSources().seed_csv() == "date,tickers\n"

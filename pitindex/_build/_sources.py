"""Where the build's upstream data comes from: the port, and its live adapter.

Everything the build reads from the network goes through :class:`Sources`.
:class:`LiveSources` is the production adapter (the only module that
talks HTTP); tests pass an in-memory adapter, so every index builds
offline.
"""

from __future__ import annotations

import re
import time
from typing import Protocol

import requests

from ._sec import USER_AGENT as SEC_USER_AGENT
from ._seed import GITHUB_REPO
from ._wiki import _normalize_ticker

WIKI_API = "https://en.wikipedia.org/w/api.php"
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"

USER_AGENT = "pitindex (+https://github.com/arielnacamulli/pitindex) python-requests"

_SEED_FILE = re.compile(r"S&P\s*500\s*Historical\s*Components.*\.csv$", re.IGNORECASE)
_REVISION_PAUSE_S = 0.3  # courtesy pause between rendered-revision fetches


class Sources(Protocol):
    """The upstream sources of one build."""

    def page(self, url: str) -> str:
        """Rendered HTML of a Wikipedia article."""
        ...

    def revisions(self, title: str) -> list[tuple[int, str]]:
        """``(revid, ISO timestamp)`` of every revision of an article, oldest first."""
        ...

    def revision_html(self, revid: int) -> str | None:
        """Rendered HTML of one revision; None when the wiki cannot render it."""
        ...

    def seed_csv(self) -> str:
        """The fja05680 'S&P 500 Historical Components' CSV."""
        ...

    def sec_ticker_map(self) -> dict[str, str]:
        """Ticker (dot notation) → zero-padded CIK, from the SEC's company_tickers.json."""
        ...

    def sec_confirms(self, cik: str, ticker: str) -> bool | None:
        """Whether the SEC submissions of ``cik`` list ``ticker``; None when unknown."""
        ...


class LiveSources:
    """Wikipedia, GitHub and the SEC over HTTP. Any failure raises."""

    def __init__(self, timeout: int = 30) -> None:
        self._timeout = timeout
        self._sec_map: dict[str, str] | None = None

    def _get(
        self, url: str, params: dict | None = None, *, user_agent: str = USER_AGENT, timeout: int | None = None
    ) -> requests.Response:
        r = requests.get(
            url, params=params, headers={"User-Agent": user_agent}, timeout=timeout or self._timeout
        )
        r.raise_for_status()
        return r

    def page(self, url: str) -> str:
        return self._get(url).text

    def revisions(self, title: str) -> list[tuple[int, str]]:
        out: list[tuple[int, str]] = []
        cont: dict[str, str] = {}
        while True:
            j = self._get(
                WIKI_API,
                {
                    "action": "query",
                    "prop": "revisions",
                    "titles": title,
                    "rvprop": "ids|timestamp",
                    "rvlimit": 500,
                    "rvdir": "newer",
                    "format": "json",
                    "formatversion": 2,
                    **cont,
                },
            ).json()
            out += [(rev["revid"], rev["timestamp"]) for rev in j["query"]["pages"][0].get("revisions", [])]
            cont = j.get("continue") or {}
            if not cont:
                return out

    def revision_html(self, revid: int) -> str | None:
        time.sleep(_REVISION_PAUSE_S)
        params = {"action": "parse", "oldid": revid, "prop": "text", "format": "json"}
        j = self._get(WIKI_API, params, timeout=60).json()
        if "error" in j:
            return None
        return j["parse"]["text"]["*"]

    def seed_csv(self) -> str:
        listing = requests.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/contents",
            headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
            timeout=self._timeout,
        )
        listing.raise_for_status()
        candidates = sorted(
            (
                item
                for item in listing.json()
                if item.get("type") == "file" and _SEED_FILE.search(item.get("name", ""))
            ),
            key=lambda item: item["name"],
            reverse=True,
        )
        if not candidates:
            raise RuntimeError(
                f"Could not find a seed CSV in {GITHUB_REPO}. Repository structure may have changed."
            )
        return self._get(candidates[0]["download_url"], timeout=60).text

    def sec_ticker_map(self) -> dict[str, str]:
        if self._sec_map is None:  # one fetch per build, shared by every index
            rows = self._get(SEC_TICKERS_URL, user_agent=SEC_USER_AGENT).json().values()
            out: dict[str, str] = {}
            for row in rows:
                ticker = _normalize_ticker(str(row.get("ticker", "")))
                cik = str(row.get("cik_str", "")).strip()
                if ticker and cik.isdigit():
                    out[ticker] = cik.zfill(10)
            if len(out) < 5000:  # the real file carries ~10k tickers
                raise RuntimeError(f"SEC ticker map suspiciously small ({len(out)} entries).")
            self._sec_map = out
        return self._sec_map

    def sec_confirms(self, cik: str, ticker: str) -> bool | None:
        try:
            listed = self._get(SEC_SUBMISSIONS_URL.format(cik=cik.zfill(10)), user_agent=SEC_USER_AGENT)
            tickers = {_normalize_ticker(t) for t in listed.json().get("tickers", [])}
        except (requests.RequestException, ValueError):
            return None  # the caller stays conservative
        return _normalize_ticker(ticker) in tickers


__all__ = ["LiveSources", "Sources"]

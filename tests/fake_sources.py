"""An in-memory adapter for the build's upstream sources, plus page builders.

Stands in for Wikipedia (rendered articles, revision history), the
fja05680 GitHub dataset and the SEC, so every index builds offline.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from html import escape


@dataclass
class FakeSources:
    pages: dict[str, str] = field(default_factory=dict)  # url -> rendered article
    revision_log: dict[str, list[tuple[int, str]]] = field(default_factory=dict)  # title -> history
    revision_pages: dict[int, str | None] = field(default_factory=dict)  # revid -> rendered revision
    seed: str = ""
    sec_map: dict[str, str] = field(default_factory=dict)
    sec_listed: dict[str, set[str]] = field(default_factory=dict)  # cik -> tickers its filings list
    rendered: list[int] = field(default_factory=list)  # revids asked for, in order

    def page(self, url: str) -> str:
        return self.pages[url]

    def revisions(self, title: str) -> list[tuple[int, str]]:
        return list(self.revision_log[title])

    def revision_html(self, revid: int) -> str | None:
        self.rendered.append(revid)
        return self.revision_pages[revid]

    def seed_csv(self) -> str:
        return self.seed

    def sec_ticker_map(self) -> dict[str, str]:
        return dict(self.sec_map)

    def sec_confirms(self, cik: str, ticker: str) -> bool | None:
        listed = self.sec_listed.get(cik)
        return None if listed is None else ticker in listed


def roster_page(tickers: Iterable[str], *, ciks: dict[str, str] | None = None) -> str:
    """A 'List of S&P NNN companies' article (CIK column only when ``ciks`` is given)."""
    cik_head = "<th>CIK</th>" if ciks is not None else ""
    rows = []
    for t in sorted(tickers):
        cik_cell = f"<td>{(ciks or {}).get(t, '')}</td>" if ciks is not None else ""
        rows.append(f"<tr><td>{t}</td><td>{t} Inc.</td><td>Industrials</td>{cik_cell}</tr>")
    return (
        '<html><body><table class="wikitable" id="constituents">'
        f"<tr><th>Symbol</th><th>Security</th><th>GICS Sector</th>{cik_head}</tr>"
        f"{''.join(rows)}</table></body></html>"
    )


def changes_page(rows: Iterable[tuple[str, str | None, str | None]]) -> str:
    """A 'Historical components' article: one (ISO date, added, removed) per row."""
    body = "".join(
        f"<tr><td>{d}</td><td>{a or ''}</td><td>{f'{a} Inc.' if a else ''}</td>"
        f"<td>{r or ''}</td><td>{f'{r} Inc.' if r else ''}</td><td>{escape('S&P rebalance')}</td></tr>"
        for d, a, r in rows
    )
    return (
        '<html><body><table class="wikitable" id="changes">'
        '<tr><th rowspan="2">Effective Date</th><th colspan="2">Added</th>'
        '<th colspan="2">Removed</th><th rowspan="2">Reason</th></tr>'
        "<tr><th>Ticker</th><th>Security</th><th>Ticker</th><th>Security</th></tr>"
        f"{body}</table></body></html>"
    )


def seed_csv(snapshots: Iterable[tuple[str, Iterable[str]]]) -> str:
    """The fja05680 layout: one row per snapshot date, tickers in one quoted cell."""
    lines = ["date,tickers"]
    lines += [f'{d},"{",".join(sorted(tickers))}"' for d, tickers in snapshots]
    return "\n".join(lines) + "\n"

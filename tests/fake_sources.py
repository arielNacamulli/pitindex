"""The build's upstream, offline: an in-memory sources adapter, page builders, index worlds.

``FakeSources`` stands in for Wikipedia (rendered articles, revision
history), the fja05680 GitHub dataset and the SEC. Each *world* is a small
upstream state for one index whose events reproduce its own roster page,
so a clean build reconciles with diff 0.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass, field
from html import escape

from pitindex._build import Inputs, RevisionBaseline, RevisionSample
from pitindex._build._wiki import ChangeEvent, parse_current_constituents
from pitindex._registry import SPECS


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
    lines += [f'{d},"{",".join(sorted(members))}"' for d, members in snapshots]
    return "\n".join(lines) + "\n"


# --- worlds ------------------------------------------------------------------------


def tickers(prefix: str, n: int) -> set[str]:
    return {f"{prefix}{i:03d}" for i in range(n)}


def sp500_world(*, final_extra: set[str] = frozenset(), final_minus: set[str] = frozenset()):
    """Seed snapshots to 2019 (A001 → NEW1 in 2010), then Wikipedia (A002 → NEW2 in 2020)."""
    spec = SPECS["sp500"]
    base = tickers("A", 500)
    mid = (base - {"A001"}) | {"NEW1"}
    final = ((mid - {"A002"}) | {"NEW2"} | final_extra) - final_minus
    sources = FakeSources(
        pages={
            spec.wiki_url: roster_page(final, ciks={}),
            # 2008 is inside the seed's window: the seed wins, OLDX never joins.
            spec.changes_url: changes_page([("2020-03-23", "NEW2", "A002"), ("2008-01-02", "OLDX", None)]),
        },
        seed=seed_csv([("2004-12-31", base), ("2005-01-03", base), ("2010-06-01", mid), ("2019-01-11", mid)]),
    )
    return sources, Inputs()


def sp400_world():
    """Bootstrapped from revisions; M001 → M400 also in the changes table, M002 → N001 only in a diff."""
    spec = SPECS["sp400"]
    base = tickers("M", 400)
    r2 = (base - {"M001"}) | {"M400"}
    r3 = (r2 - {"M002"}) | {"N001"}
    sources = FakeSources(
        pages={
            spec.wiki_url: roster_page(r3),
            # Effective after the page already showed it (announcement first).
            spec.changes_url: changes_page([("2013-06-03", "M400", "M001")]),
        },
        revision_log={
            spec.wiki_title: [
                (100, "2010-12-31T10:00:00Z"),  # before the floor: never rendered
                (101, "2011-11-20T10:00:00Z"),
                (102, "2013-05-31T10:00:00Z"),
                (103, "2026-11-30T10:00:00Z"),
            ]
        },
        revision_pages={101: roster_page(base), 102: roster_page(r2), 103: roster_page(r3)},
    )
    return sources, Inputs()


def _fill(date: str, action: str, ticker: str) -> ChangeEvent:
    return ChangeEvent(date, action, ticker, None, "derived from wiki revision diff", origin="fill")


def sp600_world():
    """Extends a committed baseline (S001 → S600 in 2022) with one new revision (S002 → S601)."""
    spec = SPECS["sp600"]
    base = tickers("S", 600)
    r2 = (base - {"S001"}) | {"S600"}
    r3 = (r2 - {"S002"}) | {"S601"}
    baseline = RevisionBaseline(
        seed_date=dt.date(2021, 3, 31),
        seed_roster=frozenset(base),
        events=(_fill("2022-01-31", "added", "S600"), _fill("2022-01-31", "removed", "S001")),
        last=RevisionSample(revid=202, timestamp="2022-01-31T10:00:00Z", roster=frozenset(r2)),
    )
    sources = FakeSources(
        pages={
            spec.wiki_url: roster_page(r3, ciks={}),
            spec.changes_url: changes_page([("2026-11-24", "S601", "S002")]),
        },
        revision_log={
            spec.wiki_title: [
                (201, "2021-03-31T10:00:00Z"),
                (202, "2022-01-31T10:00:00Z"),
                (203, "2026-11-30T10:00:00Z"),
            ]
        },
        revision_pages={203: roster_page(r3)},
    )
    return sources, Inputs(baselines={"sp600": baseline})


WORLDS = {"sp500": sp500_world, "sp400": sp400_world, "sp600": sp600_world}


def roster_on_page(sources: FakeSources, key: str) -> set[str]:
    return {c.ticker for c in parse_current_constituents(sources.pages[SPECS[key].wiki_url])}


def break_gate(sources: FakeSources, key: str) -> None:
    """Replace 30 roster-page names: the walk can no longer reach the page (> 5%)."""
    spec = SPECS[key]
    roster = sorted(roster_on_page(sources, key))
    sources.pages[spec.wiki_url] = roster_page(set(roster[30:]) | tickers("Z", 30))


def all_worlds() -> tuple[FakeSources, Inputs]:
    merged = FakeSources()
    baselines = {}
    for world in WORLDS.values():
        sources, inputs = world()
        merged.pages |= sources.pages
        merged.revision_log |= sources.revision_log
        merged.revision_pages |= sources.revision_pages
        merged.seed = merged.seed or sources.seed
        baselines |= inputs.baselines
    return merged, Inputs(baselines=baselines)

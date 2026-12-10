"""Event derivation from the Wikipedia page *revision history*.

For sp400/sp600 there is no equivalent of the fja05680 seed dataset, and
the pages' "changes" tables are measurably incomplete (see DESIGN.md §3).
This module recovers the missing events from the page history itself:

1. List all revisions of the page.
2. Sample the last revision of each calendar month.
3. Render + parse the constituents table at each sample (lenient: falls
   back to header-based table detection for revisions that predate the
   stable ``id="constituents"`` markup), rejecting rosters outside the
   index's sanity band.
4. Diff consecutive rosters into add/remove events, dated at the
   revision timestamp (an upper bound on the effective date — PIT-safe).

The derived events form a :class:`RevisionBaseline`, committed under
``data/`` (events CSV + state JSON) so that weekly builds only extend the
tail instead of re-rendering 15 years of revisions. :func:`extend` only
*proposes* the next baseline; it is written by the build's commit step,
after the index has passed its gate.
"""

from __future__ import annotations

import csv
import datetime as dt
import itertools
import json
from dataclasses import dataclass
from pathlib import Path

from bs4 import BeautifulSoup
from loguru import logger as log

from .._dataset import is_ticker
from .._registry import IndexSpec

from ._sources import Sources
from ._wiki import ChangeEvent, parse_constituents_table


@dataclass(frozen=True)
class RevisionSample:
    revid: int
    timestamp: str  # full ISO timestamp from the API
    roster: frozenset[str]

    @property
    def date(self) -> str:
        return self.timestamp[:10]


@dataclass(frozen=True)
class RevisionBaseline:
    """Seed roster and fill events derived from the page history so far."""

    seed_date: dt.date
    seed_roster: frozenset[str]
    events: tuple[ChangeEvent, ...]  # every fill event, before any dedupe
    last: RevisionSample  # where the next build resumes

    @classmethod
    def load(cls, directory: Path, key: str) -> RevisionBaseline | None:
        events_csv, state_json = _files(directory, key)
        if not (events_csv.exists() and state_json.exists()):
            return None
        with events_csv.open("r", encoding="utf-8") as f:
            events = tuple(
                ChangeEvent(
                    date=row["date"],
                    action=row["action"],
                    ticker=row["ticker"],
                    name=row["name"] or None,
                    reason=row["reason"] or None,
                    origin="fill",  # everything in the baseline is revision-derived
                )
                for row in csv.DictReader(f)
            )
        with state_json.open("r", encoding="utf-8") as f:
            state = json.load(f)
        return cls(
            seed_date=dt.date.fromisoformat(state["seed_date"]),
            seed_roster=frozenset(state["seed_roster"]),
            events=events,
            last=RevisionSample(
                revid=state["last_revid"],
                timestamp=state["last_rev_timestamp"],
                roster=frozenset(state["last_roster"]),
            ),
        )

    def save(self, directory: Path, key: str) -> None:
        events_csv, state_json = _files(directory, key)
        directory.mkdir(parents=True, exist_ok=True)
        with events_csv.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["date", "action", "ticker", "name", "reason"])
            for e in sorted(self.events, key=lambda e: (e.date, e.action, e.ticker)):
                w.writerow([e.date, e.action, e.ticker, e.name or "", e.reason or ""])
        with state_json.open("w", encoding="utf-8") as f:
            json.dump(
                {
                    "seed_date": self.seed_date.isoformat(),
                    "seed_roster": sorted(self.seed_roster),
                    "last_revid": self.last.revid,
                    "last_rev_timestamp": self.last.timestamp,
                    "last_roster": sorted(self.last.roster),
                },
                f,
                indent=1,
            )


def _files(directory: Path, key: str) -> tuple[Path, Path]:
    return directory / f"{key}_revision_events.csv", directory / f"{key}_revision_state.json"


def monthly_samples(revisions: list[tuple[int, str]], after: str | None = None) -> list[tuple[int, str]]:
    """Last revision of each calendar month (plus the very last revision).

    ``after`` (ISO timestamp) restricts to strictly-newer revisions — used
    to extend an existing baseline without re-rendering its window.
    """
    if after:
        revisions = [rv for rv in revisions if rv[1] > after]
    by_month: dict[str, tuple[int, str]] = {}
    for revid, ts in revisions:
        by_month[ts[:7]] = (revid, ts)  # revisions are oldest-first: keeps the last
    picked = sorted(by_month.values(), key=lambda rv: rv[1])
    if revisions and (not picked or picked[-1][0] != revisions[-1][0]):
        picked.append(revisions[-1])
    return picked


def parse_revision_roster(html: str, band: tuple[int, int]) -> frozenset[str] | None:
    """The roster of one rendered revision; None when no table yields an in-band roster."""
    soup = BeautifulSoup(html, "lxml")
    tables = []
    table = soup.find("table", id="constituents")
    if table is not None:
        tables = [table]
    else:
        # Pre-2021 revisions lack the stable id: consider every table whose
        # header carries both a symbol/ticker and a company/security column,
        # largest first.
        for t in soup.find_all("table"):
            first_row = t.find("tr")
            if first_row is None:
                continue
            hdr = " ".join(c.get_text(" ", strip=True).lower() for c in first_row.find_all(["th", "td"]))
            if ("symbol" in hdr or "ticker" in hdr) and ("security" in hdr or "company" in hdr):
                tables.append(t)
        tables.sort(key=lambda t: len(t.find_all("tr")), reverse=True)

    for t in tables:
        try:
            roster = frozenset(c.ticker for c in parse_constituents_table(t))
        except RuntimeError:
            continue
        junk = sorted(h for h in roster if not is_ticker(h))
        if junk:
            # A broken cell (a red template link, a row missing a cell) hides
            # the member's real ticker: dropping just that row would diff
            # into a removal now and a re-add later. The whole sample goes.
            log.warning("roster holds handles that are not tickers, sample skipped: {}", junk)
            continue
        if band[0] <= len(roster) <= band[1]:
            return roster
        log.debug("roster size {} outside band {}", len(roster), band)
    return None


def derive_fill_events(samples: list[RevisionSample]) -> list[ChangeEvent]:
    """Diff consecutive sampled rosters into add/remove events."""
    events: list[ChangeEvent] = []
    for prev, cur in itertools.pairwise(samples):
        provenance = f"derived from wiki revision diff (rev {cur.revid} @ {cur.date}, prev {prev.date})"
        for t in sorted(cur.roster - prev.roster):
            events.append(
                ChangeEvent(
                    date=cur.date, action="added", ticker=t, name=None, reason=provenance, origin="fill"
                )
            )
        for t in sorted(prev.roster - cur.roster):
            events.append(
                ChangeEvent(
                    date=cur.date, action="removed", ticker=t, name=None, reason=provenance, origin="fill"
                )
            )
    return events


def extend(baseline: RevisionBaseline | None, spec: IndexSpec, sources: Sources) -> RevisionBaseline:
    """The baseline extended with every monthly sample newer than its last one.

    Without a baseline, bootstraps one: the seed is the first usable
    revision at or after about ``spec.start_date``. Writes nothing.
    """
    revisions = sources.revisions(spec.wiki_title)
    log.info("{}: {} revisions in page history", spec.wiki_title, len(revisions))
    if baseline is not None:
        samples = [baseline.last]
        picked = monthly_samples(revisions, after=baseline.last.timestamp)
    else:
        samples = []
        # Start sampling one month before the floor so the seed snapshot
        # is the newest usable revision at or before start_date.
        floor = (spec.start_date - dt.timedelta(days=45)).isoformat()
        picked = [rv for rv in monthly_samples(revisions) if rv[1][:10] >= floor]

    skipped = 0
    for revid, ts in picked:
        html = sources.revision_html(revid)
        roster = parse_revision_roster(html, spec.roster_band) if html is not None else None
        if roster is None:
            log.debug("rev {}: no usable roster", revid)
            skipped += 1
            continue
        samples.append(RevisionSample(revid=revid, timestamp=ts, roster=roster))

    if not samples:
        raise RuntimeError(f"{spec.wiki_title}: no parseable revision found at or after {spec.start_date}.")
    new_events = derive_fill_events(samples)
    log.info(
        "{}: {} baseline + {} new fill events ({} samples skipped)",
        spec.wiki_title,
        len(baseline.events) if baseline else 0,
        len(new_events),
        skipped,
    )
    if baseline is None:
        return RevisionBaseline(
            seed_date=dt.date.fromisoformat(samples[0].date),
            seed_roster=samples[0].roster,
            events=tuple(new_events),
            last=samples[-1],
        )
    return RevisionBaseline(
        seed_date=baseline.seed_date,
        seed_roster=baseline.seed_roster,
        events=baseline.events + tuple(new_events),
        last=samples[-1],
    )


__all__ = [
    "RevisionBaseline",
    "RevisionSample",
    "derive_fill_events",
    "extend",
    "monthly_samples",
    "parse_revision_roster",
]

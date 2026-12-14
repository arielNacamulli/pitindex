"""The shipped dataset of one index: its files, its event log and the walk.

An index ships as three CSVs — the seed roster at the coverage floor, the
chronological event log, and today's roster with metadata. Membership at
``T`` is the seed with every event dated ``<= T`` applied in log order.

This module is the only definition of that format and of its semantics:
the build writes through :func:`write_index`, the runtime reads through
:func:`read_index`, and both walk the log with :func:`apply` /
:func:`roster_at`. No network, no pandas.
"""

from __future__ import annotations

import csv
import datetime as dt
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Protocol

SEED_COLUMNS = ("effective_date", "ticker")
CHANGES_COLUMNS = ("date", "action", "ticker", "name", "reason")
CURRENT_COLUMNS = ("ticker", "name", "cik", "gics_sector", "gics_sub_industry", "date_added")
METADATA_FILE = "build_metadata.json"

# A ticker as the shipped files spell it: 1-6 alphanumerics plus an optional
# .X class suffix (BRK.B). Anything else in a ticker column is a parsing
# artefact (a company name, a sector, a broken template link) and must not
# reach the event log; see DESIGN.md §3c and §3e.
_TICKER_SHAPE = re.compile(r"^[A-Z0-9]{1,6}(\.[A-Z])?$")

# Same-day order of the event log: removals first, so a ticker that leaves
# and is reissued on one day ends up a member. The build's 'renamed'
# pseudo-action (never shipped: it is emitted as a removed/added pair)
# sits between them.
_ACTION_RANK = {"removed": 0, "renamed": 1, "added": 2}


@dataclass(frozen=True)
class Event:
    date: dt.date
    action: str  # 'added' | 'removed'
    ticker: str
    name: str | None
    reason: str | None


@dataclass(frozen=True)
class CurrentEntry:
    ticker: str
    name: str
    cik: str | None  # zero-padded to 10 digits
    gics_sector: str | None
    gics_sub_industry: str | None
    date_added: dt.date | None


@dataclass(frozen=True)
class IndexData:
    """Everything one index ships: seed roster, event log, current roster."""

    seed_date: dt.date
    seed: frozenset[str]
    events: tuple[Event, ...]
    current: tuple[CurrentEntry, ...]


class _Orderable(Protocol):
    @property
    def date(self) -> object: ...
    @property
    def action(self) -> str: ...
    @property
    def ticker(self) -> str: ...


def is_ticker(handle: str) -> bool:
    """Whether ``handle`` has the shape of a ticker in the shipped files."""
    return _TICKER_SHAPE.match(handle) is not None


def event_order(e: _Orderable) -> tuple:
    """Sort key of the event log: date, then removals → renames → additions, then ticker."""
    return (e.date, _ACTION_RANK.get(e.action, len(_ACTION_RANK)), e.ticker)


def apply(roster: set[str], action: str, ticker: str) -> bool:
    """Apply one add/remove to ``roster`` in place.

    Returns False, leaving the roster as it was, when the event does not
    fit it: an add of a member or a remove of a non-member.
    """
    if action == "added":
        if ticker in roster:
            return False
        roster.add(ticker)
        return True
    if action == "removed":
        if ticker not in roster:
            return False
        roster.discard(ticker)
        return True
    raise ValueError(f"unknown action {action!r} for {ticker}")


def roster_at(seed: Iterable[str], events: Iterable[Event], as_of: dt.date) -> set[str]:
    """Membership at the end of ``as_of``: the seed walked through the log (in log order)."""
    roster = set(seed)
    for ev in events:
        if ev.date > as_of:
            break
        apply(roster, ev.action, ev.ticker)
    return roster


@dataclass(frozen=True)
class Span:
    """One stretch of membership: a member at the end of every day in ``[start, end)``."""

    ticker: str
    start: dt.date
    end: dt.date | None  # None: still a member at the end of the log
    opened_by: Event | None  # None: the seed roster
    closed_by: Event | None  # None: still open


def membership_spans(data: IndexData) -> list[Span]:
    """The log as membership spans, by ticker then start; an event that does not apply opens or closes nothing."""
    roster = set(data.seed)
    opened: dict[str, tuple[dt.date, Event | None]] = dict.fromkeys(data.seed, (data.seed_date, None))
    spans: list[Span] = []
    for ev in sorted(data.events, key=event_order):
        if not apply(roster, ev.action, ev.ticker):
            continue
        if ev.action == "added":
            opened[ev.ticker] = (ev.date, ev)
        else:
            start, by = opened.pop(ev.ticker)
            spans.append(Span(ev.ticker, start, ev.date, by, ev))
    spans += [Span(t, start, None, by, None) for t, (start, by) in opened.items()]
    return sorted(spans, key=lambda s: (s.ticker, s.start))


# --- files -------------------------------------------------------------------


def index_files(key: str) -> tuple[str, str, str]:
    """File names of one index: (seed, changes, current)."""
    return f"{key}_seed.csv", f"{key}_changes.csv", f"{key}_current.csv"


def write_index(directory: Path, key: str, data: IndexData) -> None:
    seed_name, changes_name, current_name = index_files(key)
    directory.mkdir(parents=True, exist_ok=True)
    _write_csv(
        directory / seed_name,
        SEED_COLUMNS,
        ([data.seed_date.isoformat(), t] for t in sorted(data.seed)),
    )
    _write_csv(
        directory / changes_name,
        CHANGES_COLUMNS,
        (
            [e.date.isoformat(), e.action, e.ticker, e.name or "", e.reason or ""]
            for e in sorted(data.events, key=event_order)
        ),
    )
    _write_csv(
        directory / current_name,
        CURRENT_COLUMNS,
        (
            [
                c.ticker,
                c.name,
                c.cik or "",
                c.gics_sector or "",
                c.gics_sub_industry or "",
                c.date_added.isoformat() if c.date_added else "",
            ]
            for c in sorted(data.current, key=lambda c: c.ticker)
        ),
    )


def read_index(key: str, open_text: Callable[[str], IO[str]]) -> IndexData:
    """Read one index; ``open_text(name)`` opens a data file for reading."""
    seed_name, changes_name, current_name = index_files(key)
    seed_rows = _read_csv(open_text, seed_name)
    if not seed_rows:
        raise RuntimeError(f"Seed roster CSV for {key} is empty.")
    events = [
        Event(
            date=dt.date.fromisoformat(r["date"]),
            action=r["action"],
            ticker=r["ticker"],
            name=r["name"] or None,
            reason=r["reason"] or None,
        )
        for r in _read_csv(open_text, changes_name)
    ]
    current = [
        CurrentEntry(
            ticker=r["ticker"],
            name=r["name"],
            cik=r["cik"] or None,
            gics_sector=r["gics_sector"] or None,
            gics_sub_industry=r["gics_sub_industry"] or None,
            date_added=_date_or_none(r.get("date_added") or ""),
        )
        for r in _read_csv(open_text, current_name)
    ]
    return IndexData(
        seed_date=dt.date.fromisoformat(seed_rows[0]["effective_date"]),
        seed=frozenset(r["ticker"] for r in seed_rows),
        events=tuple(sorted(events, key=event_order)),
        current=tuple(current),
    )


def _write_csv(path: Path, columns: tuple[str, ...], rows: Iterable[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(columns)
        w.writerows(rows)


def _read_csv(open_text: Callable[[str], IO[str]], name: str) -> list[dict[str, str]]:
    with open_text(name) as f:
        return list(csv.DictReader(f))


def _date_or_none(s: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(s) if s else None
    except ValueError:
        return None


__all__ = [
    "CHANGES_COLUMNS",
    "CURRENT_COLUMNS",
    "METADATA_FILE",
    "SEED_COLUMNS",
    "CurrentEntry",
    "Event",
    "IndexData",
    "Span",
    "apply",
    "event_order",
    "index_files",
    "is_ticker",
    "membership_spans",
    "read_index",
    "roster_at",
    "write_index",
]

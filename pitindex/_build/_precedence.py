"""One index per ticker per day: the precedence pass and the disjointness gate.

S&P's indices are disjoint, but the sources are not: the S&P 400 page kept
names for years after they had joined the S&P 500, and a move between two
indices is often dated differently on each side (pitindex#5). The build
settles it in two steps, after every index has passed its own gate and
before anything is written (DESIGN.md §11):

1. :func:`clip` gives each day a ticker is listed in two indices to the one
   that comes first in :data:`pitindex._registry.PRECEDENCE`, the larger:
   the other index loses those member-days. Its removal moves to the day
   the ticker joined the larger index, its addition to the day it left,
   and a span wholly inside the larger index's goes. A moved or new event
   says so in its reason (``index precedence: …``), with the date the
   source gave.
2. :func:`overlaps` is the gate: it lists every day a ticker is still in
   two indices. After the clip only an index the build did not touch can
   be behind one, so the pipeline refuses the build that would create it.

The names the clipped days hide (the S&P 400's real members on those
days) are not reconstructed: no source dates them.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass, replace

from .._dataset import Event, IndexData, Span, membership_spans
from .._registry import PRECEDENCE

REASON_PREFIX = "index precedence"


@dataclass(frozen=True)
class Clip:
    """Member-days one index gave to a larger one: ``ticker`` in ``[start, end)``."""

    index: str
    ticker: str
    start: dt.date
    end: dt.date | None  # None: to the end of the log
    to: str

    def days(self, until: dt.date) -> int:
        return ((self.end or until) - self.start).days


@dataclass(frozen=True)
class Overlap:
    """``ticker`` is a member of both ``first`` and ``second`` on every day in ``[start, end)``."""

    ticker: str
    first: str
    second: str
    start: dt.date
    end: dt.date | None

    def describe(self) -> str:
        end = f"to {self.end - dt.timedelta(days=1)}" if self.end else "onwards"
        return f"{self.ticker} in {self.first} and {self.second} from {self.start} {end}"


def clip(key: str, data: IndexData, higher: Mapping[str, IndexData]) -> tuple[IndexData, list[Clip]]:
    """``data`` without the member-days its tickers spend in an index of ``higher``.

    ``higher`` holds the final data of the indices that come before ``key``
    in the precedence order; they must be disjoint among themselves (clip
    them first, in order). Returns ``data`` itself when nothing overlaps.
    """
    taken: dict[str, list[tuple[dt.date, dt.date | None, str]]] = {}
    for other, other_data in higher.items():
        for s in membership_spans(other_data):
            taken.setdefault(s.ticker, []).append((s.start, s.end, other))
    for intervals in taken.values():
        intervals.sort(key=lambda i: i[0])

    spans = membership_spans(data)
    clips: list[Clip] = []
    kept: list[_Piece] = []
    for span in spans:
        pieces, span_clips = _subtract(key, span, taken.get(span.ticker, []))
        kept += pieces
        clips += span_clips
    if not clips:
        return data, []

    seed = frozenset(p.span.ticker for p in kept if p.start == data.seed_date and p.opened_by is None)
    events = [ev for p in kept for ev in p.events()]
    open_tickers = {p.span.ticker for p in kept if p.end is None}
    clipped = replace(
        data,
        seed=seed,
        events=tuple(events),
        current=tuple(c for c in data.current if c.ticker in open_tickers),
    )
    return clipped, clips


def overlaps(datasets: Mapping[str, IndexData]) -> list[Overlap]:
    """Every stretch of days a ticker is a member of two of ``datasets``."""
    by_ticker: dict[str, list[tuple[str, Span]]] = {}
    for key, data in datasets.items():
        for s in membership_spans(data):
            by_ticker.setdefault(s.ticker, []).append((key, s))
    found: list[Overlap] = []
    for ticker, spans in sorted(by_ticker.items()):
        for i, (a, sa) in enumerate(spans):
            for b, sb in spans[i + 1 :]:
                if a == b:
                    continue
                start = max(sa.start, sb.start)
                end = _min_end(sa.end, sb.end)
                if end is None or start < end:
                    first, second = sorted((a, b), key=_rank)
                    found.append(Overlap(ticker, first, second, start, end))
    return sorted(found, key=lambda o: (o.start, o.ticker))


# --- internals ---------------------------------------------------------------------


@dataclass(frozen=True)
class _Piece:
    """What is left of a span after the clip, with the events that open and close it."""

    span: Span
    start: dt.date
    end: dt.date | None
    opened_by: Event | None  # None: the seed (only when start is the seed date and the span's own)
    closed_by: Event | None

    def events(self) -> list[Event]:
        return [e for e in (self.opened_by, self.closed_by) if e is not None]


def _subtract(
    key: str, span: Span, taken: list[tuple[dt.date, dt.date | None, str]]
) -> tuple[list[_Piece], list[Clip]]:
    pieces: list[_Piece] = []
    clips: list[Clip] = []
    start: dt.date | None = span.start
    opened_by = span.opened_by
    for t_start, t_end, other in taken:
        assert start is not None
        lo = max(start, t_start)
        hi = _min_end(span.end, t_end)
        if hi is not None and lo >= hi:
            continue  # no overlap with this interval
        clips.append(Clip(key, span.ticker, lo, hi, other))
        holds_the_rest = t_end is None or (span.end is not None and t_end >= span.end)
        if start < t_start:
            # A member until the day it joined the larger index.
            replaces = span.closed_by if holds_the_rest else None
            closed_by = _moved(span, "removed", t_start, other, replaces=replaces)
            pieces.append(_Piece(span, start, t_start, opened_by, closed_by))
        if t_end is None or holds_the_rest:
            start = None  # the larger index holds the rest of the span
            break
        # A member again from the day it left the larger index.
        start = t_end
        opened_by = _moved(span, "added", t_end, other, replaces=span.opened_by if not pieces else None)
    if start is not None:
        pieces.append(_Piece(span, start, span.end, opened_by, span.closed_by))
    return pieces, clips


def _moved(span: Span, action: str, day: dt.date, other: str, *, replaces: Event | None) -> Event:
    """The event that opens or closes a clipped piece, citing the source event it replaces."""
    verb = "joined" if action == "removed" else "left"
    reason = f"{REASON_PREFIX}: {verb} {other} on {day}"
    if replaces is not None and replaces.date != day:
        source = f"{replaces.date}: {replaces.reason}" if replaces.reason else f"{replaces.date}"
        reason += f"; the source dated it {source}"
    name = next((e.name for e in (span.opened_by, span.closed_by) if e is not None and e.name), None)
    return Event(day, action, span.ticker, name, reason)


def _min_end(a: dt.date | None, b: dt.date | None) -> dt.date | None:
    if a is None:
        return b
    if b is None:
        return a
    return min(a, b)


def _rank(key: str) -> int:
    return PRECEDENCE.index(key) if key in PRECEDENCE else len(PRECEDENCE)


__all__ = ["REASON_PREFIX", "Clip", "Overlap", "clip", "overlaps"]

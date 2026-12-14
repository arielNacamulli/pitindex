"""One index per ticker per day: the clip that gives a shared day to the larger index, and the gate (pitindex#5)."""

from __future__ import annotations

import datetime as dt

from pitindex._build._precedence import clip, overlaps
from pitindex._dataset import CurrentEntry, Event, IndexData, membership_spans, roster_at

D = dt.date.fromisoformat
FLOOR = D("2011-11-20")


def _index(seed: set[str], *events: tuple[str, str, str], current: set[str] = frozenset()) -> IndexData:
    return IndexData(
        seed_date=FLOOR,
        seed=frozenset(seed),
        events=tuple(Event(D(d), a, t, f"{t} Inc.", "source reason") for d, a, t in events),
        current=tuple(CurrentEntry(t, f"{t} Inc.", None, None, None, None) for t in sorted(current)),
    )


def _member(data: IndexData, ticker: str, on: str) -> bool:
    return ticker in roster_at(data.seed, data.events, D(on))


def _events(data: IndexData, ticker: str) -> list[tuple[str, str, str | None]]:
    return [(e.date.isoformat(), e.action, e.reason) for e in data.events if e.ticker == ticker]


def test_a_removal_dated_after_the_promotion_moves_to_the_promotion():
    sp500 = _index({"A"}, ("2015-03-23", "added", "X"))
    sp400 = _index({"X", "M"}, ("2015-05-20", "removed", "X"))

    clipped, clips = clip("sp400", sp400, {"sp500": sp500})

    assert _member(clipped, "X", "2015-03-22")
    assert not _member(clipped, "X", "2015-03-23")
    assert _events(clipped, "X") == [
        (
            "2015-03-23",
            "removed",
            "index precedence: joined sp500 on 2015-03-23; the source dated it 2015-05-20: source reason",
        )
    ]
    assert [(c.ticker, c.start, c.end, c.to) for c in clips] == [
        ("X", D("2015-03-23"), D("2015-05-20"), "sp500")
    ]
    assert clips[0].days(D("2026-12-07")) == 58


def test_an_addition_dated_before_the_demotion_moves_to_the_demotion():
    sp500 = _index({"X"}, ("2019-12-23", "removed", "X"))
    sp400 = _index({"M"}, ("2019-12-13", "added", "X"))

    clipped, _ = clip("sp400", sp400, {"sp500": sp500})

    assert not _member(clipped, "X", "2019-12-22")
    assert _member(clipped, "X", "2019-12-23")
    assert _events(clipped, "X") == [
        (
            "2019-12-23",
            "added",
            "index precedence: left sp500 on 2019-12-23; the source dated it 2019-12-13: source reason",
        )
    ]


def test_a_span_inside_the_larger_index_goes_seed_included():
    sp500 = _index({"EW"})
    sp400 = _index({"EW", "M"}, ("2013-11-19", "removed", "EW"))

    clipped, clips = clip("sp400", sp400, {"sp500": sp500})

    assert clipped.seed == {"M"}
    assert _events(clipped, "EW") == []
    assert [(c.start, c.end) for c in clips] == [(FLOOR, D("2013-11-19"))]


def test_a_stay_in_the_larger_index_splits_the_span():
    sp500 = _index(set(), ("2014-01-02", "added", "X"), ("2014-06-02", "removed", "X"))
    sp400 = _index({"X"})

    clipped, _ = clip("sp400", sp400, {"sp500": sp500})

    assert clipped.seed == {"X"}
    assert [(d, a) for d, a, _ in _events(clipped, "X")] == [
        ("2014-01-02", "removed"),
        ("2014-06-02", "added"),
    ]
    assert _member(clipped, "X", "2014-01-01")
    assert not _member(clipped, "X", "2014-03-01")
    assert _member(clipped, "X", "2014-06-02")


def test_an_open_overlap_leaves_the_smaller_index_and_its_current_roster():
    sp400 = _index({"M"}, ("2026-09-21", "added", "CORT"), current={"M", "CORT"})
    sp600 = _index({"CORT", "S"}, current={"CORT", "S"})

    clipped, clips = clip("sp600", sp600, {"sp400": sp400})

    assert [(d, a) for d, a, _ in _events(clipped, "CORT")] == [("2026-09-21", "removed")]
    assert {c.ticker for c in clipped.current} == {"S"}
    assert clips[0].end is None


def test_a_disjoint_index_is_returned_as_is():
    sp500 = _index({"A"})
    sp400 = _index({"M"}, ("2015-01-02", "added", "N"))

    clipped, clips = clip("sp400", sp400, {"sp500": sp500})

    assert clipped is sp400
    assert clips == []


def test_clipping_in_precedence_order_leaves_no_overlap():
    sp500 = _index({"X"}, ("2016-01-04", "removed", "X"), ("2016-01-04", "added", "Y"))
    sp400 = _index({"X", "Y"}, ("2016-02-01", "removed", "X"))
    sp600 = _index({"X", "Y", "Z"})
    assert len(overlaps({"sp500": sp500, "sp400": sp400, "sp600": sp600})) == 6  # X and Y, three pairs each

    sp400, _ = clip("sp400", sp400, {"sp500": sp500})
    sp600, _ = clip("sp600", sp600, {"sp500": sp500, "sp400": sp400})

    assert overlaps({"sp500": sp500, "sp400": sp400, "sp600": sp600}) == []
    # sp600 keeps only the days neither larger index holds: X once the S&P 400 lets it go.
    assert [(s.ticker, s.start, s.end) for s in membership_spans(sp600)] == [
        ("X", D("2016-02-01"), None),
        ("Z", FLOOR, None),
    ]


def test_overlaps_name_the_larger_index_first():
    sp400 = _index({"X"})
    sp500 = _index(set(), ("2018-10-01", "added", "X"), ("2020-12-28", "removed", "X"))

    [o] = overlaps({"sp400": sp400, "sp500": sp500})

    assert (o.ticker, o.first, o.second, o.start, o.end) == (
        "X",
        "sp500",
        "sp400",
        D("2018-10-01"),
        D("2020-12-28"),
    )
    assert o.describe() == "X in sp500 and sp400 from 2018-10-01 to 2020-12-27"

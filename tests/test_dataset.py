"""The shipped dataset: one index's files, their event log and its walk (unit, offline)."""

from __future__ import annotations

import datetime as dt

import pytest

from pitindex._dataset import CurrentEntry, Event, IndexData, read_index, roster_at, write_index

D = dt.date


def _read(directory, key):
    return read_index(key, lambda name: (directory / name).open("r", encoding="utf-8"))


def test_written_index_reads_back_in_log_order(tmp_path):
    data = IndexData(
        seed_date=D(2020, 1, 2),
        seed=frozenset({"AAA", "BBB"}),
        events=(
            Event(D(2020, 3, 1), "added", "ZZZ", "Zed Corp", "joined"),
            Event(D(2020, 3, 1), "removed", "BBB", None, None),
            Event(D(2020, 2, 1), "added", "CCC", "Cee & Co, Inc.", None),
        ),
        current=(
            CurrentEntry("ZZZ", "Zed Corp", "0000000042", "Energy", "Oil", D(2020, 3, 1)),
            CurrentEntry("AAA", "Aye", None, None, None, None),
        ),
    )
    write_index(tmp_path, "sp500", data)

    back = _read(tmp_path, "sp500")
    assert back.seed_date == D(2020, 1, 2)
    assert back.seed == {"AAA", "BBB"}
    # Chronological; on one day removals come before additions.
    assert [(e.date, e.action, e.ticker) for e in back.events] == [
        (D(2020, 2, 1), "added", "CCC"),
        (D(2020, 3, 1), "removed", "BBB"),
        (D(2020, 3, 1), "added", "ZZZ"),
    ]
    assert back.events[0].name == "Cee & Co, Inc."
    assert back.events[2].reason == "joined"
    assert [c.ticker for c in back.current] == ["AAA", "ZZZ"]
    assert back.current[1] == data.current[0]


def test_files_keep_their_published_columns(tmp_path):
    """Pre-refactor builds and pip-installed readers share these files."""
    write_index(
        tmp_path,
        "sp400",
        IndexData(
            seed_date=D(2012, 1, 3),
            seed=frozenset({"AAA"}),
            events=(Event(D(2013, 1, 1), "removed", "AAA", None, "gone"),),
            current=(CurrentEntry("BBB", "Bee", "0000000007", "Energy", "Oil", None),),
        ),
    )
    assert (tmp_path / "sp400_seed.csv").read_text().splitlines() == [
        "effective_date,ticker",
        "2012-01-03,AAA",
    ]
    assert (tmp_path / "sp400_changes.csv").read_text().splitlines() == [
        "date,action,ticker,name,reason",
        "2013-01-01,removed,AAA,,gone",
    ]
    assert (tmp_path / "sp400_current.csv").read_text().splitlines() == [
        "ticker,name,cik,gics_sector,gics_sub_industry,date_added",
        "BBB,Bee,0000000007,Energy,Oil,",
    ]


def test_roster_at_walks_the_log_up_to_the_date():
    seed = frozenset({"AAA", "BBB"})
    events = [
        Event(D(2020, 2, 1), "added", "CCC", None, None),
        Event(D(2020, 3, 1), "removed", "AAA", None, None),
    ]
    assert roster_at(seed, events, D(2020, 1, 31)) == {"AAA", "BBB"}
    assert roster_at(seed, events, D(2020, 2, 1)) == {"AAA", "BBB", "CCC"}
    assert roster_at(seed, events, D(2020, 12, 31)) == {"BBB", "CCC"}


def test_same_day_ticker_reuse_ends_with_the_new_member(tmp_path):
    """A ticker that leaves and is reissued on one day: the removal applies first."""
    write_index(
        tmp_path,
        "sp600",
        IndexData(
            seed_date=D(2021, 4, 1),
            seed=frozenset({"XYZ"}),
            events=(
                Event(D(2022, 5, 2), "added", "XYZ", "New XYZ", None),
                Event(D(2022, 5, 2), "removed", "XYZ", "Old XYZ", None),
            ),
            current=(),
        ),
    )
    back = _read(tmp_path, "sp600")
    assert roster_at(back.seed, back.events, D(2022, 5, 2)) == {"XYZ"}


def test_unknown_action_is_refused():
    with pytest.raises(ValueError, match="unknown action"):
        roster_at(frozenset(), [Event(D(2020, 1, 1), "renamed", "AAA", None, None)], D(2020, 1, 1))

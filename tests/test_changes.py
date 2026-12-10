"""The public view of the event log: ``get_changes`` and ``PitIndex.changes``."""

from __future__ import annotations

import datetime as dt

import pandas as pd

import pitindex


def test_changes_carry_the_rename_reasons():
    log = pitindex.get_changes()
    assert list(log.columns) == ["date", "action", "ticker", "name", "reason"]
    day = log[log["date"] == dt.date(2022, 6, 9)]
    fb = day[day["ticker"] == "FB"].iloc[0]
    meta = day[day["ticker"] == "META"].iloc[0]
    assert (fb["action"], fb["reason"]) == ("removed", "rename → META: Facebook renamed Meta Platforms.")
    assert (meta["action"], meta["reason"]) == ("added", "rename ← FB: Facebook renamed Meta Platforms.")


def test_replaying_the_changes_from_the_floor_gives_the_membership():
    idx = pitindex.PitIndex("sp400")
    roster = set(idx.as_of(idx.coverage_start)["ticker"])
    as_of = dt.date(2023, 6, 30)
    log = pitindex.get_changes("sp400")
    for ev in log[(log["date"] > idx.coverage_start) & (log["date"] <= as_of)].itertuples():
        if ev.action == "added":
            roster.add(ev.ticker)
        else:
            roster.discard(ev.ticker)
    assert roster == set(idx.as_of(as_of)["ticker"])


def test_composite_merges_the_three_logs_with_an_index_column():
    log = pitindex.get_changes("sp1500")
    assert list(log.columns) == ["date", "action", "ticker", "name", "reason", "index"]
    assert set(log["index"]) == set(pitindex.PHYSICAL_INDICES)
    for key in pitindex.PHYSICAL_INDICES:
        own = log[log["index"] == key].drop(columns="index").reset_index(drop=True)
        pd.testing.assert_frame_equal(own, pitindex.get_changes(key))
    assert log["date"].is_monotonic_increasing


def test_class_changes_matches_function():
    pd.testing.assert_frame_equal(pitindex.PitIndex("sp600").changes(), pitindex.get_changes("sp600"))

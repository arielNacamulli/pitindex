"""The build, offline: every index from fake upstream sources, committed only after its gate.

The worlds in ``tests/fake_sources.py`` reconcile cleanly; tests change
one thing and watch the outcome through ``build_index`` (in memory) or
``run`` (written to a temporary destination).
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import replace
from pathlib import Path

import pytest

from pitindex._build import (
    Destination,
    Inputs,
    ReconciliationError,
    build_index,
    refresh,
    run,
)
from pitindex._build._precedence import overlaps
from pitindex._build._wiki import ChangeEvent
from pitindex._dataset import is_ticker, read_index, roster_at
from pitindex._registry import PHYSICAL_INDICES, SPECS
from tests.fake_sources import (
    WORLDS,
    FakeSources,
    all_worlds,
    break_gate,
    changes_page,
    roster_on_page,
    roster_page,
    sp400_world,
    sp500_world,
    sp600_world,
    tickers,
)

REPO = Path(__file__).resolve().parent.parent
TODAY = dt.date(2026, 12, 7)
NOW = "2026-12-07T06:00:00+00:00"
OLD = "2026-11-30T06:00:00+00:00"
D = dt.date.fromisoformat


def _build(key: str, sources: FakeSources, inputs: Inputs):
    return build_index(SPECS[key], sources, inputs, today=TODAY)


def _member(build, ticker: str, on: str) -> bool:
    return ticker in roster_at(build.data.seed, build.data.events, D(on))


# --- one index, in memory -------------------------------------------------------


@pytest.mark.parametrize("key", PHYSICAL_INDICES)
def test_every_index_builds_offline_and_its_log_reproduces_the_roster(key):
    sources, inputs = WORLDS[key]()
    build = _build(key, sources, inputs)
    assert build.key == key
    assert build.report.diff_ratio == 0
    assert roster_at(build.data.seed, build.data.events, TODAY) == roster_on_page(sources, key)
    assert {c.ticker for c in build.data.current} == roster_on_page(sources, key)
    assert build.meta["events_count"] == len(build.data.events)


def test_sp500_history_is_the_seed_then_wikipedia():
    build = _build("sp500", *sp500_world())
    assert build.data.seed_date == D("2005-01-03")
    assert _member(build, "A001", "2010-05-31")
    assert not _member(build, "A001", "2010-06-01")
    assert _member(build, "NEW1", "2010-06-01")
    assert _member(build, "A002", "2020-03-22")
    assert _member(build, "NEW2", "2020-03-23")
    assert not any(e.ticker == "OLDX" for e in build.data.events)
    assert build.baseline is None


def test_revision_bootstrap_seeds_from_the_first_usable_revision():
    sources, inputs = sp400_world()
    build = _build("sp400", sources, inputs)
    assert build.data.seed_date == D("2011-11-20")
    assert build.data.seed == tickers("M", 400)
    assert sources.rendered == [101, 102, 103]
    assert build.baseline is not None
    assert build.baseline.last.revid == 103


def test_a_fill_explained_by_the_changes_table_takes_its_precise_date():
    build = _build("sp400", *sp400_world())
    m400 = [e for e in build.data.events if e.ticker == "M400"]
    # The 2013-05-31 revision showed it early; the effective date wins (no look-ahead).
    assert [(e.date, e.action) for e in m400] == [(D("2013-06-03"), "added")]
    assert not _member(build, "M400", "2013-06-02")
    # M002 → N001 exists only as a revision diff: dated at the revision.
    assert _member(build, "N001", "2026-11-30")
    assert not _member(build, "N001", "2026-11-29")


def test_revision_baseline_extends_from_its_last_sample():
    sources, inputs = sp600_world()
    build = _build("sp600", sources, inputs)
    assert sources.rendered == [203]  # nothing at or before the baseline's last sample
    assert build.data.seed_date == D("2021-03-31")
    assert build.baseline is not None
    assert build.baseline.last.revid == 203
    assert {(e.date, e.action, e.ticker) for e in build.baseline.events} == {
        ("2022-01-31", "added", "S600"),
        ("2022-01-31", "removed", "S001"),
        ("2026-11-30", "added", "S601"),
        ("2026-11-30", "removed", "S002"),
    }
    # The shipped log prefers the changes table's date over the new fill's.
    assert _member(build, "S601", "2026-11-24")
    assert _member(build, "S600", "2022-01-31")


def test_a_fill_undoing_a_roster_flip_is_kept():
    """WBS/SUI, sp400 2026: the roster page reverted a change, then restored it."""
    sources, inputs = sp600_world()
    spec = SPECS["sp600"]
    r3 = roster_on_page(sources, "sp600")
    flipped = (r3 - {"S601"}) | {"S002"}
    sources.pages[spec.changes_url] = changes_page([("2026-09-24", "S601", "S002")])
    sources.revision_log[spec.wiki_title][2:] = [
        (203, "2026-09-30T10:00:00Z"),  # echoes the changes table: dropped
        (204, "2026-10-31T10:00:00Z"),  # the page flips back
        (205, "2026-11-30T10:00:00Z"),  # and restores the change: must survive
    ]
    sources.revision_pages = {203: roster_page(r3), 204: roster_page(flipped), 205: roster_page(r3)}
    build = _build("sp600", sources, inputs)
    assert _member(build, "S601", "2026-09-24")
    assert _member(build, "S002", "2026-10-31")
    assert not _member(build, "S002", "2026-11-30")
    assert _member(build, "S601", "2026-11-30")
    assert build.report.diff_ratio == 0


@pytest.mark.parametrize(
    "junk",
    [
        "Template:Investors Exchange link",  # sp400 2019: IBKR's cell held a red template link
        "Industrials",  # sp400 2020: FCN's row lost a cell, the sector slid into the ticker column
    ],
)
def test_a_revision_whose_roster_holds_a_non_ticker_is_skipped(junk):
    """pitindex#2: a bad cell must not turn a member into a removal plus a phantom add."""
    sources, inputs = sp400_world()
    # Revision 102 (2013-05-31) as the world has it, with M010's ticker cell broken.
    r2 = (roster_on_page(sources, "sp400") - {"N001"}) | {"M002"}
    sources.revision_pages[102] = roster_page((r2 - {"M010"}) | {junk})
    build = _build("sp400", sources, inputs)
    assert 102 in sources.rendered
    assert build.baseline is not None
    assert not any(e.ticker == junk.upper() for e in build.baseline.events)
    assert not any(e.ticker == junk.upper() for e in build.data.events)
    # M010 stays a member throughout; the skipped sample leaves no gap.
    assert not any(e.ticker == "M010" for e in build.data.events)
    assert _member(build, "M010", "2015-01-01")
    assert build.report.diff_ratio == 0


def test_a_rename_fires_only_in_the_index_holding_the_old_ticker():
    renames = (ChangeEvent("2015-06-01", "renamed", "A010", None, "rebrand", new_ticker="A010X"),)
    sources, _ = sp500_world(final_extra={"A010X"}, final_minus={"A010"})
    sp500 = _build("sp500", sources, Inputs(renames=renames))
    assert _member(sp500, "A010", "2015-05-31")
    assert _member(sp500, "A010X", "2015-06-01")
    assert not _member(sp500, "A010", "2015-06-01")
    assert sp500.report.renames_applied == 1

    sources, _ = sp400_world()
    sp400 = _build("sp400", sources, Inputs(renames=renames))
    assert sp400.report.renames_skipped == 1
    assert not any(e.ticker == "A010X" for e in sp400.data.events)


def test_a_manual_event_closes_a_gap_no_source_records():
    manual = {"sp500": (ChangeEvent("2012-03-01", "removed", "A003", None, "manual override: delisted"),)}
    sources, _ = sp500_world(final_minus={"A003"})
    build = _build("sp500", sources, Inputs(manual=manual))
    assert _member(build, "A003", "2012-02-29")
    assert not _member(build, "A003", "2012-03-01")
    assert build.report.synthetic_events_added == 0


def test_a_rename_stands_for_the_same_day_removal_and_addition_it_explains():
    # The changes table records A002 -> NEW2 as a plain removal and addition,
    # the way it records WLTW -> WTW (pitindex#4): the rename keeps its tag.
    renames = (ChangeEvent("2020-03-23", "renamed", "A002", None, "ticker change", new_ticker="NEW2"),)
    sources, _ = sp500_world()
    build = _build("sp500", sources, Inputs(renames=renames))
    day = [(e.action, e.ticker, e.name, e.reason) for e in build.data.events if e.date == D("2020-03-23")]
    assert day == [
        ("removed", "A002", "A002 Inc.", "rename → NEW2: ticker change"),
        ("added", "NEW2", "A002 Inc.", "rename ← A002: ticker change"),
    ]
    assert build.report.renames_applied == 1


def test_a_dropped_source_event_never_reaches_the_walk():
    # The KORS/CPRI shape: the seed moves A001 to NEW1 in 2010, the ticker
    # really changed in 2012. Drop the seed's pair, let the rename date it.
    dropped = {
        "sp500": (
            ChangeEvent("2010-06-01", "removed", "A001", None, "seed error"),
            ChangeEvent("2010-06-01", "added", "NEW1", None, "seed error"),
        ),
        "sp400": (ChangeEvent("2010-06-01", "removed", "A001", None, "another index: ignored"),),
    }
    renames = (ChangeEvent("2012-01-03", "renamed", "A001", None, "ticker change", new_ticker="NEW1"),)
    sources, _ = sp500_world()
    build = _build("sp500", sources, Inputs(renames=renames, dropped=dropped))
    assert _member(build, "A001", "2011-06-01")
    assert not _member(build, "NEW1", "2011-06-01")
    assert _member(build, "NEW1", "2012-01-03")
    assert not _member(build, "A001", "2012-01-03")
    assert build.meta["source_events_dropped"] == 2
    assert build.report.synthetic_events_added == 0


def test_sec_map_fills_the_ciks_the_roster_page_lacks():
    sources, inputs = sp400_world()  # the S&P 400 page has no CIK column
    sources.sec_map = {"M005": "0000000555"}
    build = _build("sp400", sources, inputs)
    by_ticker = {c.ticker: c for c in build.data.current}
    assert by_ticker["M005"].cik == "0000000555"
    assert by_ticker["M006"].cik is None
    assert build.meta["cik_filled_from_sec"] == 1


def test_the_gate_rejects_a_log_that_cannot_reach_the_roster():
    sources, inputs = sp400_world()
    break_gate(sources, "sp400")
    with pytest.raises(ReconciliationError) as exc:
        _build("sp400", sources, inputs)
    assert exc.value.report.diff_ratio > 0.05
    assert "Z000" in exc.value.report.missing_from_walk


def test_a_roster_outside_the_sanity_band_is_refused():
    sources, inputs = sp500_world()
    sources.pages[SPECS["sp500"].wiki_url] = roster_page(tickers("A", 100))
    with pytest.raises(RuntimeError, match="sanity band"):
        _build("sp500", sources, inputs)


def test_the_gate_refuses_a_committed_input_holding_a_non_ticker():
    """Baselines and curated CSVs never pass through the parser: the gate checks them too."""
    sources, inputs = sp600_world()
    baseline = inputs.baselines["sp600"]
    junk = ChangeEvent(
        "2022-01-31", "added", "INDUSTRIALS", None, "derived from wiki revision diff", origin="fill"
    )
    inputs = Inputs(baselines={"sp600": replace(baseline, events=(*baseline.events, junk))})
    with pytest.raises(ValueError, match="INDUSTRIALS"):
        _build("sp600", sources, inputs)


def test_a_current_roster_holding_a_non_ticker_is_refused():
    """Dropping the row would ship a synthetic removal of a real member, dated today."""
    sources, inputs = sp400_world()
    roster = roster_on_page(sources, "sp400")
    sources.pages[SPECS["sp400"].wiki_url] = roster_page((roster - {"M010"}) | {"Industrials"})
    with pytest.raises(RuntimeError, match="INDUSTRIALS"):
        _build("sp400", sources, inputs)


# --- the run: build everything, then commit ---------------------------------------


def _destination(tmp_path: Path, *, baselines: bool = True) -> Destination:
    return Destination(
        data_dir=tmp_path / "pkg",
        baseline_dir=tmp_path / "state" if baselines else None,
        log_path=tmp_path / "log" / "build_log.md",
    )


def _files(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


PREVIOUS = {"sp500": "PREVA", "sp400": "PREVM", "sp600": "PREVS"}  # one member each, disjoint


def _previous_state(dest: Destination) -> None:
    """Last week's committed files, as sentinels: readable, since a build is clipped against them."""
    assert dest.baseline_dir is not None
    dest.data_dir.mkdir(parents=True)
    dest.baseline_dir.mkdir(parents=True)
    for key in PHYSICAL_INDICES:
        files = {
            "seed": f"effective_date,ticker\n{SPECS[key].start_date},{PREVIOUS[key]}\n",
            "changes": "date,action,ticker,name,reason\n",
            "current": f"ticker,name,cik,gics_sector,gics_sub_industry,date_added\n{PREVIOUS[key]},previous,,,,\n",
        }
        for kind, text in files.items():
            (dest.data_dir / f"{key}_{kind}.csv").write_text(text)
    for key in ("sp400", "sp600"):
        (dest.baseline_dir / f"{key}_revision_events.csv").write_text(f"previous {key} events\n")
        (dest.baseline_dir / f"{key}_revision_state.json").write_text(f"previous {key} state\n")
    meta = {"build_timestamp_utc": OLD, "indices": {k: {"end_date": "2026-11-30"} for k in PHYSICAL_INDICES}}
    (dest.data_dir / "build_metadata.json").write_text(json.dumps(meta))


def _read(dest: Destination, key: str):
    return read_index(key, lambda name: (dest.data_dir / name).open(encoding="utf-8"))


def _metadata(dest: Destination) -> dict:
    return json.loads((dest.data_dir / "build_metadata.json").read_text())


def test_run_commits_every_index_to_the_destination(tmp_path):
    sources, inputs = all_worlds()
    dest = _destination(tmp_path)

    assert run(PHYSICAL_INDICES, sources, inputs, dest, today=TODAY, built_at=NOW) == ()

    for key in PHYSICAL_INDICES:
        data = _read(dest, key)
        assert roster_at(data.seed, data.events, TODAY) == roster_on_page(sources, key)
    meta = _metadata(dest)
    assert set(meta["indices"]) == set(PHYSICAL_INDICES)
    assert all(s["build_timestamp_utc"] == NOW for s in meta["indices"].values())
    assert meta["start_date"] == "2005-01-03"  # legacy top-level sp500 keys
    assert set(_files(tmp_path / "state")) == {
        "sp400_revision_events.csv",
        "sp400_revision_state.json",
        "sp600_revision_events.csv",
        "sp600_revision_state.json",
    }
    assert "# sp400" in dest.log_path.read_text()
    assert {p.name for p in tmp_path.iterdir()} == {"pkg", "state", "log"}


def test_a_failed_gate_writes_nothing(tmp_path):
    sources, inputs = all_worlds()
    break_gate(sources, "sp400")
    dest = _destination(tmp_path)
    _previous_state(dest)
    before = {d: _files(tmp_path / d) for d in ("pkg", "state")}

    # sp500 passes first, but nothing lands until every gate has passed.
    assert run(PHYSICAL_INDICES, sources, inputs, dest, today=TODAY, built_at=NOW) == ("sp400",)

    assert {d: _files(tmp_path / d) for d in ("pkg", "state")} == before
    assert "Z000" in dest.log_path.read_text()


def test_keep_going_commits_the_indices_that_passed(tmp_path):
    sources, inputs = all_worlds()
    break_gate(sources, "sp400")
    dest = _destination(tmp_path)
    _previous_state(dest)

    failed = run(PHYSICAL_INDICES, sources, inputs, dest, keep_going=True, today=TODAY, built_at=NOW)

    assert failed == ("sp400",)
    assert _read(dest, "sp400").seed == {PREVIOUS["sp400"]}
    assert (tmp_path / "state" / "sp400_revision_state.json").read_text() == "previous sp400 state\n"
    assert _read(dest, "sp500").seed_date == D("2005-01-03")
    assert json.loads((tmp_path / "state" / "sp600_revision_state.json").read_text())["last_revid"] == 203
    sections = _metadata(dest)["indices"]
    # The failed index keeps its section *and* its real build time.
    assert sections["sp400"] == {"end_date": "2026-11-30", "build_timestamp_utc": OLD}
    assert sections["sp500"]["build_timestamp_utc"] == NOW
    assert sections["sp600"]["build_timestamp_utc"] == NOW


def test_a_source_failure_stops_the_run_unless_keep_going(tmp_path):
    sources, inputs = all_worlds()
    del sources.pages[SPECS["sp600"].changes_url]
    dest = _destination(tmp_path)

    with pytest.raises(KeyError):
        run(PHYSICAL_INDICES, sources, inputs, dest, today=TODAY, built_at=NOW)
    assert not (tmp_path / "pkg").exists()

    failed = run(PHYSICAL_INDICES, sources, inputs, dest, keep_going=True, today=TODAY, built_at=NOW)
    assert failed == ("sp600",)
    assert set(_metadata(dest)["indices"]) == {"sp500", "sp400"}
    assert "Build failed before reconciliation" in dest.log_path.read_text()


@pytest.mark.parametrize("keep_going", [False, True])  # True: what the weekly refresh runs
def test_a_day_in_two_indices_goes_to_the_larger_one(tmp_path, keep_going):
    sources, inputs = all_worlds()
    # The S&P 400 page lists A010, an S&P 500 member throughout, until its 2013 revision.
    sources.revision_pages[101] = roster_page(tickers("M", 400) | {"A010"})
    dest = _destination(tmp_path)

    failed = run(PHYSICAL_INDICES, sources, inputs, dest, keep_going=keep_going, today=TODAY, built_at=NOW)

    assert failed == ()  # resolved by precedence, not refused

    sp400 = _read(dest, "sp400")
    assert "A010" not in sp400.seed
    assert not any(e.ticker == "A010" for e in sp400.events)
    assert overlaps({key: _read(dest, key) for key in PHYSICAL_INDICES}) == []
    assert _metadata(dest)["indices"]["sp400"]["precedence_clipped_spans"] == 1
    assert _metadata(dest)["indices"]["sp500"]["precedence_clipped_spans"] == 0
    assert "- A010 2011-11-20 → 2013-05-30" in dest.log_path.read_text()


def _old_sp400_listing_a010(dest: Destination) -> None:
    """Last week's S&P 400 files, still listing A010, which every new S&P 500 build holds."""
    _previous_state(dest)
    (dest.data_dir / "sp400_seed.csv").write_text("effective_date,ticker\n2012-01-03,A010\n")


def test_an_overlap_with_an_index_not_rebuilt_is_refused(tmp_path):
    sources, inputs = all_worlds()
    dest = _destination(tmp_path)
    _old_sp400_listing_a010(dest)
    before = _files(tmp_path / "pkg")

    assert run(["sp500"], sources, inputs, dest, today=TODAY, built_at=NOW) == ("sp500",)

    assert _files(tmp_path / "pkg") == before
    log = dest.log_path.read_text()
    assert "## Refused: sp500" in log
    assert "- A010 in sp500 and sp400 from 2012-01-03 onwards" in log


def test_keep_going_refuses_the_build_an_index_left_as_it_was_would_overlap(tmp_path):
    sources, inputs = all_worlds()
    break_gate(sources, "sp400")
    dest = _destination(tmp_path)
    _old_sp400_listing_a010(dest)

    failed = run(PHYSICAL_INDICES, sources, inputs, dest, keep_going=True, today=TODAY, built_at=NOW)

    assert failed == ("sp400", "sp500")
    assert _read(dest, "sp500").seed == {PREVIOUS["sp500"]}
    sections = _metadata(dest)["indices"]
    assert sections["sp500"]["build_timestamp_utc"] == OLD
    assert sections["sp600"]["build_timestamp_utc"] == NOW


def test_without_a_baseline_dir_no_revision_baseline_is_written(tmp_path):
    sources, inputs = all_worlds()
    dest = _destination(tmp_path, baselines=False)
    assert run(PHYSICAL_INDICES, sources, inputs, dest, today=TODAY, built_at=NOW) == ()
    assert not list(tmp_path.rglob("*_revision_*"))


def test_refresh_rebuilds_the_cache_and_nothing_else(tmp_path):
    sources, inputs = all_worlds()
    cache = tmp_path / "cache"

    refresh(cache, sources=sources, inputs=inputs)

    names = {p.name for p in cache.iterdir()}
    assert names == {
        *(f"{k}_{kind}.csv" for k in PHYSICAL_INDICES for kind in ("seed", "changes", "current")),
        "build_metadata.json",
        "build_log.md",
    }  # no revision baselines: the next refresh resumes from the shipped ones
    assert [p.name for p in tmp_path.iterdir()] == ["cache"]


def test_a_failed_refresh_leaves_the_cache_as_it_was(tmp_path):
    sources, inputs = all_worlds()
    cache = tmp_path / "cache"
    refresh(cache, sources=sources, inputs=inputs)
    before = {n: b for n, b in _files(cache).items() if n != "build_log.md"}

    break_gate(sources, "sp600")
    with pytest.raises(RuntimeError, match=r"sp600.*cache was left as it was"):
        refresh(cache, sources=sources, inputs=inputs)

    assert {n: b for n, b in _files(cache).items() if n != "build_log.md"} == before


# --- inputs ------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["sp400", "sp600"])
def test_committed_baselines_round_trip_byte_identically(tmp_path, key):
    baseline = Inputs.load(REPO / "data").baselines[key]
    baseline.save(tmp_path, key)
    for name in (f"{key}_revision_events.csv", f"{key}_revision_state.json"):
        assert (tmp_path / name).read_bytes() == (REPO / "data" / name).read_bytes()


def test_inputs_load_the_curated_csvs(tmp_path):
    (tmp_path / "ticker_renames.csv").write_text(
        "date,old_ticker,new_ticker,reason\n2019-08-08,TMK,GL,Torchmark renamed Globe Life.\n,X,,\n"
    )
    (tmp_path / "manual_events.csv").write_text(
        "index,date,action,ticker,name,reason\n"
        ",2008-09-15,removed,LEH,Lehman,pre-0.2 row: sp500\n"
        "sp400,2015-04-07,removed,IGT,IGT,acquired\n"
        "sp400,2015-04-07,renamed,IGT,IGT,unknown action: skipped\n"
    )
    (tmp_path / "dropped_events.csv").write_text(
        "index,date,action,ticker,reason\n"
        "sp500,2016-01-04,added,CPRI,seed lists Michael Kors twice\n"
        ",2016-01-04,added,XYZ,no index: skipped\n"
        "sp500,2016-01-04,renamed,XYZ,unknown action: skipped\n"
    )
    inputs = Inputs.load(tmp_path)
    assert [(e.ticker, e.new_ticker) for e in inputs.renames] == [("TMK", "GL")]
    assert [e.ticker for e in inputs.manual["sp500"]] == ["LEH"]
    assert [e.ticker for e in inputs.manual["sp400"]] == ["IGT"]
    assert inputs.manual["sp600"] == ()
    assert [(e.date, e.action, e.ticker) for e in inputs.dropped["sp500"]] == [
        ("2016-01-04", "added", "CPRI")
    ]
    assert inputs.dropped["sp400"] == ()
    assert inputs.baselines == {}


def test_the_committed_inputs_cover_every_revision_index():
    inputs = Inputs.load(REPO / "data")
    revision_indices = {k for k, s in SPECS.items() if s.seed_strategy == "wiki_revision"}
    assert set(inputs.baselines) == revision_indices
    assert inputs.renames
    assert inputs.baselines["sp400"].seed_date == D("2011-11-20")


@pytest.mark.parametrize("key", ["sp400", "sp600"])
def test_the_committed_baselines_hold_only_tickers(key):
    baseline = Inputs.load(REPO / "data").baselines[key]
    handles = baseline.seed_roster | baseline.last.roster | {e.ticker for e in baseline.events}
    assert sorted(h for h in handles if not is_ticker(h)) == []

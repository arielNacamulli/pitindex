"""The build, offline: every index from fake upstream sources, committed only after its gate.

Each *world* is a small upstream state (Wikipedia articles and revision
history, the fja05680 seed, the SEC map) whose events reproduce its own
roster page, so a clean build reconciles with diff 0. Tests change one
thing and watch the outcome through ``build_index`` (in memory) or
``run`` (written to a temporary destination).
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from pitindex._build import (
    Destination,
    Inputs,
    ReconciliationError,
    RevisionBaseline,
    RevisionSample,
    build_index,
    refresh,
    run,
)
from pitindex._build._wiki import ChangeEvent
from pitindex._dataset import read_index, roster_at
from pitindex._registry import PHYSICAL_INDICES, SPECS
from tests.fake_sources import FakeSources, changes_page, roster_page, seed_csv

REPO = Path(__file__).resolve().parent.parent
TODAY = dt.date(2026, 12, 7)
NOW = "2026-12-07T06:00:00+00:00"
OLD = "2026-11-30T06:00:00+00:00"
D = dt.date.fromisoformat


def _tickers(prefix: str, n: int) -> set[str]:
    return {f"{prefix}{i:03d}" for i in range(n)}


def sp500_world(*, final_extra: set[str] = frozenset(), final_minus: set[str] = frozenset()):
    """Seed snapshots to 2019 (A001 → NEW1 in 2010), then Wikipedia (A002 → NEW2 in 2020)."""
    spec = SPECS["sp500"]
    base = _tickers("A", 500)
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
    base = _tickers("M", 400)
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
    base = _tickers("S", 600)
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


def _roster_on_page(sources: FakeSources, key: str) -> set[str]:
    from pitindex._build._wiki import parse_current_constituents

    return {c.ticker for c in parse_current_constituents(sources.pages[SPECS[key].wiki_url])}


def _build(key: str, sources: FakeSources, inputs: Inputs):
    return build_index(SPECS[key], sources, inputs, today=TODAY)


def _member(build, ticker: str, on: str) -> bool:
    return ticker in roster_at(build.data.seed, build.data.events, D(on))


def _break_gate(sources: FakeSources, key: str) -> None:
    """Replace 30 roster-page names: the walk can no longer reach the page (> 5%)."""
    spec = SPECS[key]
    roster = sorted(_roster_on_page(sources, key))
    sources.pages[spec.wiki_url] = roster_page(set(roster[30:]) | _tickers("Z", 30))


# --- one index, in memory -------------------------------------------------------


@pytest.mark.parametrize("key", PHYSICAL_INDICES)
def test_every_index_builds_offline_and_its_log_reproduces_the_roster(key):
    sources, inputs = WORLDS[key]()
    build = _build(key, sources, inputs)
    assert build.key == key
    assert build.report.diff_ratio == 0
    assert roster_at(build.data.seed, build.data.events, TODAY) == _roster_on_page(sources, key)
    assert {c.ticker for c in build.data.current} == _roster_on_page(sources, key)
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
    assert build.data.seed == _tickers("M", 400)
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
    r3 = _roster_on_page(sources, "sp600")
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
    _break_gate(sources, "sp400")
    with pytest.raises(ReconciliationError) as exc:
        _build("sp400", sources, inputs)
    assert exc.value.report.diff_ratio > 0.05
    assert "Z000" in exc.value.report.missing_from_walk


def test_a_roster_outside_the_sanity_band_is_refused():
    sources, inputs = sp500_world()
    sources.pages[SPECS["sp500"].wiki_url] = roster_page(_tickers("A", 100))
    with pytest.raises(RuntimeError, match="sanity band"):
        _build("sp500", sources, inputs)


# --- the run: build everything, then commit ---------------------------------------


def _all_worlds() -> tuple[FakeSources, Inputs]:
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


def _destination(tmp_path: Path, *, baselines: bool = True) -> Destination:
    return Destination(
        data_dir=tmp_path / "pkg",
        baseline_dir=tmp_path / "state" if baselines else None,
        log_path=tmp_path / "log" / "build_log.md",
    )


def _files(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _previous_state(dest: Destination) -> None:
    """Last week's committed files, as sentinels."""
    assert dest.baseline_dir is not None
    dest.data_dir.mkdir(parents=True)
    dest.baseline_dir.mkdir(parents=True)
    for key in PHYSICAL_INDICES:
        for kind in ("seed", "changes", "current"):
            (dest.data_dir / f"{key}_{kind}.csv").write_text(f"previous {key} {kind}\n")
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
    sources, inputs = _all_worlds()
    dest = _destination(tmp_path)

    assert run(PHYSICAL_INDICES, sources, inputs, dest, today=TODAY, built_at=NOW) == ()

    for key in PHYSICAL_INDICES:
        data = _read(dest, key)
        assert roster_at(data.seed, data.events, TODAY) == _roster_on_page(sources, key)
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
    sources, inputs = _all_worlds()
    _break_gate(sources, "sp400")
    dest = _destination(tmp_path)
    _previous_state(dest)
    before = {d: _files(tmp_path / d) for d in ("pkg", "state")}

    # sp500 passes first, but nothing lands until every gate has passed.
    assert run(PHYSICAL_INDICES, sources, inputs, dest, today=TODAY, built_at=NOW) == ("sp400",)

    assert {d: _files(tmp_path / d) for d in ("pkg", "state")} == before
    assert "Z000" in dest.log_path.read_text()


def test_keep_going_commits_the_indices_that_passed(tmp_path):
    sources, inputs = _all_worlds()
    _break_gate(sources, "sp400")
    dest = _destination(tmp_path)
    _previous_state(dest)

    failed = run(PHYSICAL_INDICES, sources, inputs, dest, keep_going=True, today=TODAY, built_at=NOW)

    assert failed == ("sp400",)
    assert (dest.data_dir / "sp400_changes.csv").read_text() == "previous sp400 changes\n"
    assert (tmp_path / "state" / "sp400_revision_state.json").read_text() == "previous sp400 state\n"
    assert _read(dest, "sp500").seed_date == D("2005-01-03")
    assert json.loads((tmp_path / "state" / "sp600_revision_state.json").read_text())["last_revid"] == 203
    sections = _metadata(dest)["indices"]
    # The failed index keeps its section *and* its real build time.
    assert sections["sp400"] == {"end_date": "2026-11-30", "build_timestamp_utc": OLD}
    assert sections["sp500"]["build_timestamp_utc"] == NOW
    assert sections["sp600"]["build_timestamp_utc"] == NOW


def test_a_source_failure_stops_the_run_unless_keep_going(tmp_path):
    sources, inputs = _all_worlds()
    del sources.pages[SPECS["sp600"].changes_url]
    dest = _destination(tmp_path)

    with pytest.raises(KeyError):
        run(PHYSICAL_INDICES, sources, inputs, dest, today=TODAY, built_at=NOW)
    assert not (tmp_path / "pkg").exists()

    failed = run(PHYSICAL_INDICES, sources, inputs, dest, keep_going=True, today=TODAY, built_at=NOW)
    assert failed == ("sp600",)
    assert set(_metadata(dest)["indices"]) == {"sp500", "sp400"}
    assert "Build failed before reconciliation" in dest.log_path.read_text()


def test_without_a_baseline_dir_no_revision_baseline_is_written(tmp_path):
    sources, inputs = _all_worlds()
    dest = _destination(tmp_path, baselines=False)
    assert run(PHYSICAL_INDICES, sources, inputs, dest, today=TODAY, built_at=NOW) == ()
    assert not list(tmp_path.rglob("*_revision_*"))


def test_refresh_rebuilds_the_cache_and_nothing_else(tmp_path):
    sources, inputs = _all_worlds()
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
    sources, inputs = _all_worlds()
    cache = tmp_path / "cache"
    refresh(cache, sources=sources, inputs=inputs)
    before = {n: b for n, b in _files(cache).items() if n != "build_log.md"}

    _break_gate(sources, "sp600")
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
    inputs = Inputs.load(tmp_path)
    assert [(e.ticker, e.new_ticker) for e in inputs.renames] == [("TMK", "GL")]
    assert [e.ticker for e in inputs.manual["sp500"]] == ["LEH"]
    assert [e.ticker for e in inputs.manual["sp400"]] == ["IGT"]
    assert inputs.manual["sp600"] == ()
    assert inputs.baselines == {}


def test_the_committed_inputs_cover_every_revision_index():
    inputs = Inputs.load(REPO / "data")
    revision_indices = {k for k, s in SPECS.items() if s.seed_strategy == "wiki_revision"}
    assert set(inputs.baselines) == revision_indices
    assert inputs.renames
    assert inputs.baselines["sp400"].seed_date == D("2011-11-20")

# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Install package + build/dev extras
pip install -e ".[build,dev]"

# Run all gates (mirrors CI)
ruff check pitindex tests
ruff format --check pitindex tests
mypy pitindex
pytest --cov=pitindex --cov-report=term-missing

# Run a single test
pytest tests/test_known_dates.py::test_known_membership

# Rebuild the bundled dataset from upstream sources (from the repo root)
pitindex build -v
pitindex build --index sp400 -v   # one index
pitindex build -v --keep-going    # what the weekly refresh runs (exit 2 on a failed index)

# CLI
pitindex --help
pitindex info
pitindex get --as-of 2020-12-22
pitindex get --as-of 2023-06-30 --index sp1500
pitindex history --start 2015-01-01 --end 2015-12-31
pitindex update
```

## Architecture

`pitindex` is a point-in-time index-membership lookup library, the
sister package to [`pitedgar`](https://github.com/arielNacamulli/pitedgar)
(SEC EDGAR fundamental data). Both share the "PIT" branding and the
no-look-ahead-bias philosophy: every value is stamped with the date it
became publicly known, not the date it nominally refers to.

It covers the **S&P 1500 family**: `sp500` (from 2005), `sp400` (from
2011-12), `sp600` (from 2021-03 — no free source exists earlier), plus
the virtual composite `sp1500` (query-time union, no files of its own).
Structural decisions and their rationale live in **`DESIGN.md`** — read
it before changing the pipeline architecture.

The runtime model is **event-sourcing on a tiny event log** — a seed
roster snapshot at `start_date` plus a chronological list of add/remove
events, per index. To get the membership at any point in time `T`, walk
events in order up to `T`, applying each one to a running set. Naive
O(N) walk per query is < 1 ms — there is no need for a more
sophisticated index.

### Data pipeline (`pitindex/_build/`)

The build ships inside the package but is imported only by `pitindex
build` and `pitindex.update()`; it needs the `[build]` extra (requests,
beautifulsoup4, lxml). Its shape (DESIGN.md §9-10):

- **`_pipeline.py`** — `build_index(spec, sources, inputs)` builds one
  index **in memory** and returns an `IndexBuild` (its `IndexData`, the
  revision baseline it proposes, the reconciliation report, its metadata
  section). `commit(builds, destination)` is the only step that writes.
  `run()` chains them: fail-fast commits nothing; `keep_going` commits
  the indices that passed. `Destination.checkout(root)` is the repo
  layout, `Destination.cache(dir)` the user cache (`refresh()`, behind
  `update()`). `Inputs` holds the curated CSVs and committed baselines;
  `shipped_inputs()` finds them in a wheel (`pitindex/_build/inputs/`,
  force-included from `data/`) or in a checkout (`data/`).
- **`_sources.py`** — the `Sources` port (Wikipedia pages, revision
  history, fja05680 seed, SEC map/submissions). `LiveSources` is the only
  code that talks HTTP; tests build every index offline with
  `tests/fake_sources.py`.

Per-index build specs (wiki page, floor, seed strategy, roster sanity
band) live in `pitindex/_registry.py`. Trust-ordered sources per index:

1. Seed + primary events:
   - **sp500** — **`_seed.py`** parses the
     [`fja05680/sp500`](https://github.com/fja05680/sp500) dataset (daily
     snapshots 1996→2019), normalizes the `-YYYYMM` exit-date suffix
     encoding, and computes events as diffs between consecutive
     snapshots. Primary within its window because Wikipedia's "Selected
     changes" table is not exhaustive (many 2008-financial-crisis exits
     are absent there).
   - **sp400/sp600** — **`_wikirev.py`** derives the seed roster and
     *fill events* from monthly-sampled revisions of the Wikipedia page
     itself (their changes tables leave a 9-11% diff on their own). The
     `RevisionBaseline` is committed under
     `data/{key}_revision_events.csv` + `data/{key}_revision_state.json`;
     a build only proposes the extended one, and the commit step writes it.
2. **`_wiki.py`** — parses two pages per index with BeautifulSoup: the
   roster (`#constituents`) from "List of S&P NNN companies"
   (`spec.wiki_url`), and the precise-dated change events (`#changes`)
   from "Historical components of the S&P NNN" (`spec.changes_url`).
   Wikipedia split the changes tables out of the list articles on
   2026-08-11; both pages are still read and merged, so a revert of that
   split needs no code change. When a table id goes missing the table is
   located by its header signature instead.
3. **`_renames.py`** — loads three curated CSVs:
   - `data/ticker_renames.csv` — ticker changes for continuing
     constituents (FB → META, BK → BNY, …). Global file; each rename is
     applied conditionally, only in the index holding the old ticker.
   - `data/manual_events.csv` — explicit add/remove events (with an
     `index` column) that fix known upstream errors (e.g. period-correct
     `LEH` for Lehman where the seed encodes `LEHMQ` throughout).
   - `data/dropped_events.csv` — upstream events that never happened,
     dropped before reconciliation (DESIGN.md §12). A curated rename also
     stands for a same-day removal + addition pair of its tickers.

**`_reconcile.py`** is the **reconciliation gate**: walks the seed
forward through merged events (handling `renamed` events atomically,
with the runtime's own `apply`) and compares against the current
Wikipedia roster. Fails the index if `diff_ratio > 5%`, or if any
input carries a handle that is not a ticker (`_dataset.is_ticker`;
DESIGN.md §3e). The build log lands in `data/build_log.md`.

**`_precedence.py`** runs after every per-index gate, before the commit:
a day a ticker is in two indices goes to the larger one
(`_registry.PRECEDENCE`: sp500 > sp400 > sp600), and a gate refuses a
build that would still leave a ticker in two indices on one day
(DESIGN.md §11).

Per index the commit writes under `pitindex/data/`:
- `{key}_seed.csv` — initial roster at the index floor
- `{key}_changes.csv` — chronological event log (post-reconciliation)
- `{key}_current.csv` — current roster with full metadata
- `build_metadata.json` — shared; per-index sections under `indices`
  plus legacy sp500 top-level keys

### Runtime (`pitindex/`)

- **`pitindex/_registry.py`** — the one index list: build specs of the
  physical indices, composite definition (`sp1500` = union of the three
  physical indices), validation.
- **`pitindex/_dataset.py`** — the one definition of an index's files and
  their meaning: CSV schemas, `Event`/`CurrentEntry`/`IndexData`, the log
  order (removals before additions on a day) and the walk (`apply`,
  `roster_at`). The build writes through it, the runtime reads through it.
- **`pitindex/_loader.py`** — finds the data files: the user cache
  directory (`~/.cache/pitindex/` or `$PITINDEX_CACHE_DIR`, filled by
  `pitindex.update()`) over the bundled data (`importlib.resources`).
- **`pitindex/_api.py`** — public API: `get_constituents`,
  `get_constituents_history`, `get_changes` (the event log, reasons
  included), `info` (all with `index="sp500"`),
  `update`, plus the `PitIndex` class wrapper (mirrors the
  `pitedgar.PitQuery` shape) and the `StaleDataWarning` (emitted once
  per process when the bundled data exceeds `PITINDEX_STALE_DAYS`,
  default 14). Composite queries add an `index` output column.
- **`pitindex/cli.py`** — Click-based CLI (`pitindex info|get|history|update|build`,
  `--index` on the query commands).

### How freshness works

Two complementary mechanisms:

1. **Maintainer-side**: `.github/workflows/weekly-refresh.yml` runs the
   build pipeline every Monday 06:00 UTC and commits any drift back to
   `master`. Releases cut from those commits, so `pip install -U
   pitindex` always pulls the latest weekly snapshot. It builds with
   `--keep-going`: an index that fails reconciliation keeps its previous
   files, revision baseline and metadata section (with its own
   `build_timestamp_utc`, so staleness stays honest), the others still
   refresh, and the run goes red with `data/build_log.md` in the run
   summary and the `build-log` artifact.
2. **User-side**: `_api._maybe_warn_stale()` raises
   `StaleDataWarning` on the first API call when the bundled data is
   older than the threshold, with an actionable message ("upgrade or
   call `update()`"). Configure with `PITINDEX_STALE_DAYS` env var
   (set to `0` to opt out).

### Adding a new ticker rename

The most common contribution. Append a row to
`data/ticker_renames.csv`, re-run `pitindex build`,
commit the regenerated files in `pitindex/data/`. The reconciliation
gate validates the change automatically.

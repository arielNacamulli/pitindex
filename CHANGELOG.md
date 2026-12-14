# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed
- No ticker is in two indices on the same day any more. A day the
  sources list a ticker in two indices goes to the larger one (S&P 500,
  then S&P 400, then S&P 600): the S&P 400 gives 8,811 member-days to
  the S&P 500 (51 tickers, e.g. EW and CMG until 2013-11, ROL in
  2018-2020), and the S&P 600 gives CORT, EAT, GKOS, PAYC and three more
  to the S&P 400. The names those stale rows hid are not reconstructed
  (README, limitations) (#5).
- Ticker changes and removals EDGAR dates: DV → ATGE on 2017-05-24,
  KORS → CPRI on 2019-01-02 (Michael Kors is no longer in the S&P 500
  under both tickers in 2016-2018), RBC → RRX on 2021-10-05, WLTW → WTW
  on 2022-01-10 with its rename tag back, MSGS → MSGK on 2026-10-26, and
  HCC Insurance's S&P 400 removal on 2015-10-28. PX → LIN gets its
  rename tag. The other lags of #4 are documented as source lags (#4).

### Added
- A build gate that refuses a ticker in two indices on the same day; with
  `--keep-going` the refused index keeps its previous files (#5).
- `data/dropped_events.csv`: upstream events the build drops as known
  source errors (#4).
- `build_metadata.json` counts per index the spans and days given to a
  larger index (`precedence_clipped_spans`, `precedence_clipped_days`)
  and the dropped source events (`source_events_dropped`).

### Changed
- A curated rename now stands for the same-day removal and addition a
  source records for the same ticker change (#4).

## [0.2.3] - 2026-12-10

Adds `get_changes`, the public view of the event log, and ships the
build-in-memory refactor. Bundled data as of 2026-12-07 for all three
indices. Not published to PyPI (no tag).

### Added
- `get_changes(index)` and `PitIndex.changes()`: the event log in log
  order, with columns `date, action, ticker, name, reason` (plus `index`
  for `sp1500`). It is the public way to read a ticker change's
  `rename → NEW` / `rename ← OLD` reasons, which were reachable only
  through private modules (#3).

### Fixed
- The S&P 400 history no longer carries two handles that are not tickers
  (`TEMPLATE:INVESTORS EXCHANGE LINK` in 2019, `INDUSTRIALS` in 2020),
  and Interactive Brokers (`IBKR`) is no longer missing from it between
  2019-01-21 and 2019-09-28. Both came from broken cells on the
  Wikipedia page; the committed revision baseline is corrected. The
  build now refuses such handles: a page revision holding one is
  skipped, a current roster holding one fails the index, and the
  reconciliation gate rejects them in any input.
- A build that stops at a failing index no longer leaves the indices
  built before it rewritten next to the previous `build_metadata.json`:
  every index is built in memory and nothing is written until every
  gate has passed (with `--keep-going`, until the passing ones are known).
- `pitindex.update()` run from a checkout no longer rewrites the
  repository's `data/build_log.md`; it writes only to the user cache,
  and leaves the cache untouched when an index fails.
- `pitindex.update()` and `pitindex build` work from a pip install
  (with the `[build]` extra): the build pipeline and its curated inputs
  and revision baselines now ship in the wheel. Without the extra they
  say how to install it; queries still import no build dependency.

### Changed
- The build pipeline moved from `scripts/` to `pitindex/_build/`;
  `pitindex build` replaces `python -m scripts.build_dataset` and gains
  `--keep-going` and `--repo`. It refuses a directory that is not a
  pitindex checkout, and exits 2 (was 1) when an index fails its gate.

### Removed
- `python -m scripts.build_dataset --cached-html/--cached-changes-html/--cached-seed`:
  sp500-only offline hooks. Offline builds of any index go through an
  injected sources adapter (see `tests/fake_sources.py`).

## [0.2.2] - 2026-11-24

Bundled data refreshed to 2026-11-24 for all three indices. The weekly
refresh on `master` had been failing since September, so no index had
been refreshed after 2026-09-07.

### Fixed
- Build reads change events from the new "Historical components of the
  S&P NNN" Wikipedia articles, where editors moved the changes tables on
  2026-08-11. The roster pages are still read and merged, so a revert of
  the split needs no code change.
- Tables whose `id` anchor disappears are located by their header
  signature instead of aborting the build.
- sp400 reconciliation (11.2% diff, over the 5% gate): the roster page's
  old copy of the changes table doubled events with wrong dates. Footnote
  refs like `[ 320 ]` no longer break date parsing, rowspan/colspan cells
  are expanded so rows no longer shift a column, and "Historical
  components" is the primary source, with the roster page only adding
  newer events.
- A revision-diff fill that undoes an intermediate flip (WBS/SUI, sp400,
  Sep-Oct 2026) is no longer dropped by the fill dedupe.

### Changed
- `scripts.build_dataset --keep-going`: an index that fails
  reconciliation keeps its previous files, revision baseline and
  metadata section while the others still build (exit code 2). The
  weekly refresh uses it and puts the reconciliation report in the run
  summary and a `build-log` artifact.
- Each `build_metadata.json` index section carries its own
  `build_timestamp_utc`.
- Reconciliation reports quote the Wikipedia page, table and row behind
  each anomaly.
- A manual weekly-refresh dispatch on a branch commits to that branch,
  not to `master`.
- GitHub Actions moved to their Node 24 majors: `checkout@v7`,
  `setup-python@v7`, `upload-artifact@v7`, `download-artifact@v8`.

## [0.2.1] - 2026-07-13

### Added
- Build-time CIK validation against the SEC's official
  `company_tickers.json` (`scripts/_sec.py`): fills the CIKs the S&P 400
  wiki page doesn't carry at all (+400) and corrects stale wiki CIKs.
  Disagreements are arbitrated via the SEC submissions API — the CIK
  whose filings actually list the ticker wins — so premature
  company_tickers entries (e.g. a pending ExxonMobil holdco shell
  claiming XOM) cannot override a valid roster value.

### Fixed
- Stale CIKs on the S&P 600 page, found by pitdata's cik-consistency
  cross-check: NE (pre-Chapter-11 Noble -> 0001895262), WEN (Wendy's
  International, dead 2008 -> 0000030697), FA (-> 0001210677).

## [0.2.0] - 2026-07-12

The S&P 1500 release: adds S&P 400 (MidCap), S&P 600 (SmallCap), and the
virtual `sp1500` composite alongside the existing S&P 500. Motivated by
cross-sectional factor-model work, which needs breadth and small caps.
Design rationale in the new `DESIGN.md`.

### Added
- `index=` keyword on `get_constituents`, `get_constituents_history`,
  `info`, and `PitIndex(...)`; `--index` option on the `get`, `history`,
  `info`, and `build` CLI commands. Default stays `sp500` everywhere, so
  v0.1 call shapes are unchanged.
- **sp400** dataset, PIT coverage from 2011-11-20; **sp600** dataset, PIT
  coverage from 2021-03-26 (the S&P 600 Wikipedia page carried a wrong
  ~1000-name roster before then — no free source covers the gap).
- **sp1500** virtual composite: query-time union of the three physical
  indices with an extra `index` output column; floor = max of the member
  floors.
- New event source for sp400/sp600 (`scripts/_wikirev.py`): seed roster
  and fill events derived from monthly-sampled Wikipedia page *revisions*
  (their changes tables alone leave a 9-11% roster diff). Fill events are
  dated at the revision timestamp (PIT-safe upper bound) with revid
  provenance, guarded by per-index roster sanity bands, and committed as
  an incremental baseline under `data/*_revision_events.csv`.
- Index registry: `pitindex/_registry.py` (runtime) and
  `scripts/_indices.py` (build specs).

### Changed
- Ticker renames are now **conditional**: `ticker_renames.csv` stays one
  global file and a rename fires only in the index whose roster holds the
  old ticker (new atomic `renamed` action in the reconcile walk).
  Compensating adds that abused the old unconditional semantics moved to
  `manual_events.csv`, which gained an `index` column.
- `build_metadata.json` gained per-index sections under `indices`
  (legacy sp500 top-level keys preserved for pre-0.2 consumers).
- `StaleDataWarning` fires once per process instead of once per index.
- Weekly-refresh workflow builds all three indices and commits the
  revision-baseline drift under `data/` too.

### Fixed
- BK → BNY (2026-05-21) and SATS → ECHO (2026-06-24) ticker changes were
  untracked; the sp500 build now reconciles with **zero** synthetic
  events (was 5).

## [0.1.0] - 2026-05-04

Initial release. Point-in-time S&P 500 constituents from free public sources,
with PIT coverage from 2005-01-03 through today.

### Added
- Build pipeline (`scripts/build_dataset.py`) combining three trust-ordered sources:
  the `fja05680/sp500` daily seed (1996–2019), Wikipedia "List of S&P 500
  companies" (current roster + post-2019 events), and curated CSVs in `data/`
  for ticker renames (`ticker_renames.csv`) and explicit override events
  (`manual_events.csv`) that close gaps neither source captures.
- Reconciliation gate (`scripts/_reconcile.py`): the seed roster walked
  forward through merged events must reproduce the current Wikipedia roster
  within `max_diff_ratio` (default 5%); the build fails loud above the
  threshold and dumps `data/build_log.md` for debugging.
- Runtime API:
  - `pitindex.get_constituents(as_of)` returns the membership snapshot at
    the end of the given date as a `pandas.DataFrame`
    (`ticker, name, cik, gics_sector, gics_sub_industry`).
  - `pitindex.get_constituents_history(start, end)` returns one snapshot
    per change date in the window (sparse).
  - `pitindex.update(force=False)` re-runs the build into
    `~/.cache/pitindex/`, taking precedence over the bundled data.
  - `pitindex.info()` exposes build metadata and staleness flags.
  - `pitindex.PitIndex` thin class wrapper mirroring the
    `pitedgar.PitQuery` shape (`as_of`, `history`, `info`).
- `pitindex.StaleDataWarning` automatically emitted by the runtime when
  the bundled data exceeds the freshness threshold (default 14 days,
  configurable via `PITINDEX_STALE_DAYS`).
- CLI (`pitindex info|get|history|update|build`) via Click.
- CI: `.github/workflows/ci.yml` runs ruff lint + format + mypy + pytest
  with coverage on Python 3.11 / 3.12. `weekly-refresh.yml` rebuilds the
  data every Monday 06:00 UTC and commits drift back to `master`.
  `release.yml` publishes to PyPI on tag push via OIDC trusted publishing.

[Unreleased]: https://github.com/arielNacamulli/pitindex/compare/v0.2.3...HEAD
[0.2.3]: https://github.com/arielNacamulli/pitindex/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/arielNacamulli/pitindex/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/arielNacamulli/pitindex/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/arielNacamulli/pitindex/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/arielNacamulli/pitindex/releases/tag/v0.1.0

"""The build pipeline: sources in, a committed dataset out.

The build has two steps, and only the second one writes:

1. :func:`build_index` derives one index from injected :class:`Sources`
   and :class:`Inputs`, entirely in memory: its seed, event log and
   roster (:class:`pitindex._dataset.IndexData`), the revision baseline it
   proposes, its reconciliation report and metadata section. It raises
   :class:`ReconciliationError` when the 5% gate fails.
2. :func:`commit` writes the builds that passed to a :class:`Destination`:
   per index ``KEY_seed.csv``, ``KEY_changes.csv``, ``KEY_current.csv``
   and, for sp400/sp600, ``KEY_revision_events.csv`` +
   ``KEY_revision_state.json``; then the shared ``build_metadata.json``.

:func:`run` chains them. By default it stops at the first failing index
and commits nothing; with ``keep_going`` (the weekly refresh) it builds
every index and commits those that passed, leaving each failed index's
files, revision baseline and metadata section exactly as they were. The
reconciliation reports land in the destination's ``build_log.md`` either
way.

Two destinations exist: a repository checkout (``pitindex build``, what
the weekly refresh commits) and the user cache (:func:`refresh`, behind
``pitindex.update()``).
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import unquote

from loguru import logger as log

from .._dataset import METADATA_FILE, CurrentEntry, IndexData, index_files, is_ticker, read_index, write_index
from .._registry import PHYSICAL_INDICES, PRECEDENCE, SPECS, IndexSpec

from . import _precedence, _reconcile, _renames, _sec, _seed, _wiki, _wikirev
from ._reconcile import ReconciliationError, ReconciliationReport
from ._sources import LiveSources, Sources
from ._wiki import ChangeEvent, Constituent
from ._wikirev import RevisionBaseline

RENAMES_FILE = "ticker_renames.csv"
MANUAL_FILE = "manual_events.csv"
DROPPED_FILE = "dropped_events.csv"
LOG_FILE = "build_log.md"

# A revision-diff fill event is suppressed when a precise-dated event for
# the same (ticker, action) sits within this many days of it — the fill
# and the changes-table entry describe the same underlying index change.
FILL_DEDUPE_WINDOW_DAYS = 120


@dataclass(frozen=True)
class Inputs:
    """Curated corrections and committed revision baselines: the build's local inputs."""

    renames: tuple[ChangeEvent, ...] = ()  # global: each fires only where the old ticker is held
    manual: dict[str, tuple[ChangeEvent, ...]] = field(default_factory=dict)  # per index
    baselines: dict[str, RevisionBaseline] = field(default_factory=dict)  # per wiki_revision index
    dropped: dict[str, tuple[ChangeEvent, ...]] = field(default_factory=dict)  # per index: source errors

    @classmethod
    def load(cls, directory: Path) -> Inputs:
        """Read ``ticker_renames.csv``, ``manual_events.csv``, ``dropped_events.csv`` and the baselines."""
        baselines = {key: RevisionBaseline.load(directory, key) for key in SPECS}
        return cls(
            renames=tuple(_renames.load_renames(directory / RENAMES_FILE)),
            manual={
                key: tuple(_renames.load_manual_events(directory / MANUAL_FILE, index=key)) for key in SPECS
            },
            baselines={key: b for key, b in baselines.items() if b is not None},
            dropped={
                key: tuple(_renames.load_dropped_events(directory / DROPPED_FILE, index=key)) for key in SPECS
            },
        )


@dataclass(frozen=True)
class Destination:
    """Where a commit writes.

    ``data_dir`` takes the dataset files and ``build_metadata.json``;
    ``baseline_dir`` the revision baselines (None: not persisted, e.g. a
    user-cache refresh that always resumes from the shipped baseline);
    ``log_path`` the reconciliation reports.
    """

    data_dir: Path
    baseline_dir: Path | None
    log_path: Path

    @classmethod
    def checkout(cls, root: Path) -> Destination:
        """The committed layout of a repository checkout; ValueError if ``root`` is not one."""
        if not (is_checkout(root)):
            raise ValueError(
                f"{root} is not a pitindex checkout (no pitindex/data/ and data/{RENAMES_FILE})."
            )
        return cls(
            data_dir=root / "pitindex" / "data", baseline_dir=root / "data", log_path=root / "data" / LOG_FILE
        )

    @classmethod
    def cache(cls, cache_dir: Path) -> Destination:
        """A user cache: dataset, metadata and log, no baselines (a refresh resumes from the shipped one)."""
        return cls(data_dir=cache_dir, baseline_dir=None, log_path=cache_dir / LOG_FILE)


def is_checkout(root: Path) -> bool:
    return (root / "pitindex" / "data").is_dir() and (root / "data" / RENAMES_FILE).is_file()


def shipped_inputs() -> Path:
    """The curated CSVs and revision baselines this installation was released with.

    A wheel carries them under ``pitindex/_build/inputs/`` (force-included
    from the repository's ``data/``); a checkout or editable install reads
    ``data/`` itself.
    """
    here = Path(__file__).resolve().parent
    if (here / "inputs" / RENAMES_FILE).is_file():
        return here / "inputs"
    root = here.parent.parent
    if is_checkout(root):
        return root / "data"
    raise RuntimeError(f"No build inputs found under {here / 'inputs'} or {root / 'data'}.")


@dataclass(frozen=True)
class IndexBuild:
    """One index, built and reconciled in memory; nothing written yet."""

    key: str
    data: IndexData
    baseline: RevisionBaseline | None  # proposed next revision baseline (wiki_revision indices)
    report: ReconciliationReport
    meta: dict  # this index's build_metadata.json section, minus its timestamp


def _current_entries(current: list[Constituent]) -> tuple[CurrentEntry, ...]:
    return tuple(
        CurrentEntry(
            ticker=c.ticker,
            name=c.name,
            cik=c.cik.zfill(10) if c.cik else None,
            gics_sector=c.gics_sector,
            gics_sub_industry=c.gics_sub_industry,
            date_added=_date_or_none(c.date_added),
        )
        for c in current
    )


def _date_or_none(s: str | None) -> dt.date | None:
    # 'Date added' is cosmetic: an impossible date ('2020-02-30') is dropped, not fatal.
    try:
        return dt.date.fromisoformat(s) if s else None
    except ValueError:
        return None


def _dedupe_fill_events(
    fills: list[ChangeEvent],
    precise: list[ChangeEvent],
) -> list[ChangeEvent]:
    """Drop fill events already explained by a precise-dated event nearby."""
    precise_dates: dict[tuple[str, str], list[dt.date]] = {}
    for e in precise:
        if e.action in {"added", "removed"}:
            precise_dates.setdefault((e.ticker, e.action), []).append(dt.date.fromisoformat(e.date))
        elif e.action == "renamed" and e.new_ticker:
            # A rename explains both the old-ticker removal and the
            # new-ticker addition a revision diff would observe.
            d = dt.date.fromisoformat(e.date)
            precise_dates.setdefault((e.ticker, "removed"), []).append(d)
            precise_dates.setdefault((e.new_ticker, "added"), []).append(d)

    fill_dates: dict[tuple[str, str], list[dt.date]] = {}
    for f in fills:
        fill_dates.setdefault((f.ticker, f.action), []).append(dt.date.fromisoformat(f.date))

    def reversed_between(f: ChangeEvent, a: dt.date, b: dt.date) -> bool:
        # An opposite fill for the same ticker between the precise event and
        # this fill means the roster flipped back in the meantime (WBS/SUI,
        # sp400, Sep-Oct 2026): this fill undoes that flip and is not the
        # precise event's echo, so dropping it would leave the flip standing.
        opposite = "removed" if f.action == "added" else "added"
        lo, hi = sorted((a, b))
        return any(lo < x < hi for x in fill_dates.get((f.ticker, opposite), []))

    kept: list[ChangeEvent] = []
    dropped = 0
    for f in fills:
        f_date = dt.date.fromisoformat(f.date)
        nearby = precise_dates.get((f.ticker, f.action), [])
        if any(
            abs((f_date - d).days) <= FILL_DEDUPE_WINDOW_DAYS and not reversed_between(f, d, f_date)
            for d in nearby
        ):
            dropped += 1
            continue
        kept.append(f)
    log.info("Fill dedupe: kept {}, dropped {} (explained by precise-dated events)", len(kept), dropped)
    return kept


def _drop_source_errors(
    key: str, precise: list[ChangeEvent], fills: list[ChangeEvent], errors: Iterable[ChangeEvent]
) -> tuple[list[ChangeEvent], list[ChangeEvent], int]:
    """Drop the source events ``dropped_events.csv`` names for this index; warn about those it no longer finds."""
    wanted = {(e.date, e.action, e.ticker) for e in errors}
    if not wanted:
        return precise, fills, 0
    found = {(e.date, e.action, e.ticker) for e in precise + fills} & wanted
    for date, action, ticker in sorted(wanted - found):
        log.warning("[{}] {}: no source event {} {} on {} to drop", key, DROPPED_FILE, action, ticker, date)
    kept_precise = [e for e in precise if (e.date, e.action, e.ticker) not in wanted]
    kept_fills = [e for e in fills if (e.date, e.action, e.ticker) not in wanted]
    n = len(precise) + len(fills) - len(kept_precise) - len(kept_fills)
    log.info("[{}] Dropped {} source events named in {}", key, n, DROPPED_FILE)
    return kept_precise, kept_fills, n


def _renames_supersede(
    renames: list[ChangeEvent], precise: list[ChangeEvent]
) -> tuple[list[ChangeEvent], list[ChangeEvent]]:
    """Let a curated rename stand for the same-day removal of its old ticker and addition of its new one.

    The changes table (and the seed's snapshot diffs) record some ticker
    changes as a plain removal and addition on the rename's day (WLTW → WTW,
    2022-01-10). Walked first, they leave the rename nothing to fire on, and
    the change ships without its ``rename →`` tag. A rename takes the name
    of the pair it replaces when it has none.
    """
    by_key: dict[tuple[str, str, str], list[ChangeEvent]] = {}
    for e in precise:
        if e.origin is None and e.action in {"added", "removed"}:
            by_key.setdefault((e.date, e.action, e.ticker), []).append(e)
    superseded: set[int] = set()
    out: list[ChangeEvent] = []
    for r in renames:
        pair = by_key.get((r.date, "removed", r.ticker), []) + by_key.get((r.date, "added", r.new_ticker or ""), [])
        superseded.update(id(e) for e in pair)
        name = r.name or next((e.name for e in pair if e.name), None)
        out.append(replace(r, name=name) if name != r.name else r)
    return out, [e for e in precise if id(e) not in superseded]


def build_index(
    spec: IndexSpec,
    sources: Sources,
    inputs: Inputs,
    *,
    today: dt.date,
    max_diff_ratio: float = 0.05,
) -> IndexBuild:
    """Build one index from ``sources`` and ``inputs``, in memory.

    Raises :class:`ReconciliationError` (carrying the report) when the
    event log cannot reproduce today's roster within ``max_diff_ratio``,
    and ``RuntimeError`` (or the source's own error) when a source is
    unusable — a roster outside the sanity band, a missing table.
    """
    key = spec.key

    # -- 1. Wikipedia (roster page + historical-components page) -------------
    log.info("[{}] Reading '{}' and '{}'...", key, spec.wiki_url, spec.changes_url)
    html = sources.page(spec.wiki_url)
    current = _wiki.parse_current_constituents(html)
    # Since 2026-08-11 the changes table lives on its own article; keep reading
    # the roster page too, so a revert of that split needs no code change.
    # Historical components first: it is the primary source, the roster
    # page's copy of the table only tops it up with newer events.
    wiki_events = _wiki.parse_changes(
        sources.page(spec.changes_url),
        html,
        sources=(unquote(spec.changes_url.rsplit("/", 1)[-1]), unquote(spec.wiki_url.rsplit("/", 1)[-1])),
    )
    log.info("[{}] Wikipedia: {} current constituents, {} change events", key, len(current), len(wiki_events))
    if not (spec.roster_band[0] <= len(current) <= spec.roster_band[1]):
        raise RuntimeError(
            f"[{key}] current roster size {len(current)} outside sanity band {spec.roster_band}."
        )
    junk = sorted(c.ticker for c in current if not is_ticker(c.ticker))
    if junk:
        # A broken cell hides a member's real ticker. Dropping the row would
        # ship a synthetic removal of that member, dated today.
        raise RuntimeError(f"[{key}] current roster holds handles that are not tickers: {junk}.")

    # -- 1b. Correct/fill CIKs against the SEC's official mapping ------------
    cik_corrected = cik_filled = 0
    sec_map = sources.sec_ticker_map()
    if sec_map:
        current, cik_corrected, cik_filled = _sec.correct_ciks(current, sec_map, key, sources.sec_confirms)
        if cik_corrected or cik_filled:
            log.info("[{}] CIKs: {} corrected, {} filled from SEC map", key, cik_corrected, cik_filled)

    # -- 2. Seed + primary event source, per strategy -------------------------
    baseline: RevisionBaseline | None = None
    if spec.seed_strategy == "fja05680":
        seed_effective_date, seed_roster, seed_events, last_seed_date = _seed.derive_events(
            sources.seed_csv(), spec.start_date
        )
        # Seed events are authoritative within their window; Wikipedia's
        # changes table covers only the post-seed tail.
        last_seed_iso = last_seed_date.isoformat()
        wiki_tail = [e for e in wiki_events if e.date > last_seed_iso]
        log.info(
            "[{}] {} seed-derived events (≤ {}) + {} Wikipedia events (> {})",
            key,
            len(seed_events),
            last_seed_iso,
            len(wiki_tail),
            last_seed_iso,
        )
        primary_events = seed_events + wiki_tail
        fill_events: list[ChangeEvent] = []
        seed_source = f"https://github.com/{_seed.GITHUB_REPO}"
    elif spec.seed_strategy == "wiki_revision":
        log.info("[{}] Deriving seed + fill events from the page revision history...", key)
        baseline = _wikirev.extend(inputs.baselines.get(key), spec, sources)
        seed_effective_date, seed_roster = baseline.seed_date, set(baseline.seed_roster)
        fill_events = list(baseline.events)
        # The changes table is the precise-dated source for the whole
        # window (there is no fja05680 equivalent for these indices).
        primary_events = [e for e in wiki_events if e.date >= seed_effective_date.isoformat()]
        seed_source = f"wikipedia revision history of '{spec.wiki_title}'"
    else:  # pragma: no cover - registry is static
        raise ValueError(f"Unknown seed strategy {spec.seed_strategy!r}")

    # -- 3. Curated overrides -------------------------------------------------
    primary_events, fill_events, dropped = _drop_source_errors(
        key, primary_events, fill_events, inputs.dropped.get(key, ())
    )
    rename_events, primary_events = _renames_supersede(list(inputs.renames), primary_events)
    manual_events = list(inputs.manual.get(key, ()))

    # -- 3b. Revision-diff fills only where nothing precise explains them ----
    if fill_events:
        fill_events = _dedupe_fill_events(fill_events, primary_events + rename_events + manual_events)

    # -- 4. Reconcile ----------------------------------------------------------
    log.info("[{}] Reconciling event log against current roster...", key)
    reconciled, report = _reconcile.reconcile(
        seed_roster=seed_roster,
        start_date=seed_effective_date,
        events=primary_events + fill_events + rename_events + manual_events,
        current=current,
        end_date=today,
        max_diff_ratio=max_diff_ratio,
    )
    log.info(
        "[{}] Reconciliation OK: diff_ratio={:.2f}%, {} synthetic events",
        key,
        report.diff_ratio * 100,
        report.synthetic_events_added,
    )

    meta = {
        "start_date": seed_effective_date.isoformat(),
        "end_date": today.isoformat(),
        "seed_source": seed_source,
        "wikipedia_source": spec.wiki_url,
        "wikipedia_changes_source": spec.changes_url,
        "current_size": report.current_size,
        "seed_size": report.seed_size,
        "events_count": len(reconciled),
        "diff_ratio": report.diff_ratio,
        "synthetic_events": report.synthetic_events_added,
        "renames_applied": report.renames_applied,
        "source_events_dropped": dropped,
        "cik_corrected_from_sec": cik_corrected,
        "cik_filled_from_sec": cik_filled,
    }
    data = IndexData(
        seed_date=seed_effective_date,
        seed=frozenset(seed_roster),
        events=tuple(reconciled),
        current=_current_entries(current),
    )
    return IndexBuild(key=key, data=data, baseline=baseline, report=report, meta=meta)


def commit(builds: Iterable[IndexBuild], dest: Destination, *, built_at: str) -> None:
    """Write ``builds`` to ``dest``: data files, revision baselines, then their metadata sections.

    Sections of indices not in ``builds`` are kept as they were, each with
    its own ``build_timestamp_utc``. Call only with builds that passed
    their gate; with no builds, nothing is written.
    """
    builds = list(builds)
    if not builds:
        return
    indices = _existing_sections(dest.data_dir / METADATA_FILE)
    for b in builds:
        write_index(dest.data_dir, b.key, b.data)
        if b.baseline is not None and dest.baseline_dir is not None:
            b.baseline.save(dest.baseline_dir, b.key)
        indices[b.key] = {**b.meta, "build_timestamp_utc": built_at}
    payload: dict = {"build_timestamp_utc": built_at, "indices": indices}
    # Legacy top-level sp500 keys, kept for pre-0.2 consumers of info().
    payload.update(indices.get("sp500", {}))
    with (dest.data_dir / METADATA_FILE).open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, sort_keys=True)


def _existing_sections(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    sections: dict[str, dict] = existing.get("indices", {})
    # Each section carries its own build time, so an index whose rebuild
    # fails keeps reporting (and warning about) the age of its real data.
    for section in sections.values():
        section.setdefault("build_timestamp_utc", existing.get("build_timestamp_utc"))
    return sections


def run(
    keys: Iterable[str],
    sources: Sources,
    inputs: Inputs,
    dest: Destination,
    *,
    keep_going: bool = False,
    max_diff_ratio: float = 0.05,
    today: dt.date | None = None,
    built_at: str | None = None,
) -> tuple[str, ...]:
    """Build ``keys``, commit to ``dest`` once the gates have passed, and write the build log.

    Returns the keys that failed (empty: everything was committed). By
    default the first failure stops the run and nothing is committed; a
    failure that is not a reconciliation error propagates. With
    ``keep_going`` every index is attempted and those that passed are
    committed.
    """
    today = today or dt.date.today()
    built_at = built_at or dt.datetime.now(dt.UTC).isoformat()
    built: list[IndexBuild] = []
    failed: list[str] = []
    sections: list[str] = []
    for key in keys:
        try:
            b = build_index(SPECS[key], sources, inputs, today=today, max_diff_ratio=max_diff_ratio)
        except ReconciliationError as exc:
            log.error("[{}] Reconciliation failed: {}", key, exc)
            sections.append(f"# {key}\n\n" + _reconcile.render_report_md(exc.report))
            failed.append(key)
            if not keep_going:
                break
            continue
        except Exception as exc:
            if not keep_going:
                raise
            log.exception("[{}] Build failed: {}", key, exc)
            sections.append(f"# {key}\n\nBuild failed before reconciliation: `{exc!r}`")
            failed.append(key)
            continue
        built.append(b)
        sections.append(f"# {key}\n\n" + _reconcile.render_report_md(b.report))

    if built and (keep_going or not failed):
        built, refused, section = _settle(built, dest, keep_going=keep_going, today=today)
        failed += refused
        sections.append(section)
    if keep_going or not failed:
        commit(built, dest, built_at=built_at)
    dest.log_path.parent.mkdir(parents=True, exist_ok=True)
    dest.log_path.write_text("\n\n".join(sections), encoding="utf-8")
    if failed:
        log.error(
            "Build incomplete: {} failed{}. See {}.",
            ", ".join(failed),
            "; the others were committed" if keep_going else "; nothing was committed",
            dest.log_path,
        )
    else:
        log.info(
            "Build complete ({}). Data written to {}",
            ", ".join(b.key for b in built),
            dest.data_dir,
        )
    return tuple(failed)


def _settle(
    built: list[IndexBuild], dest: Destination, *, keep_going: bool, today: dt.date
) -> tuple[list[IndexBuild], list[str], str]:
    """Give each day a ticker is in two indices to the larger one, then refuse what still overlaps.

    Each build is clipped against the indices before it in ``PRECEDENCE``:
    their new build, or the files ``dest`` holds for one not rebuilt. An
    overlap can survive only against an index left as it was, and the build
    that creates it is refused: with ``keep_going`` it keeps its previous
    files and the others are settled again; otherwise nothing is committed.
    Returns the settled builds, the refused keys and the build-log section.
    """
    pending = {b.key: b for b in built}
    existing = {key: _existing_index(dest, key) for key in PHYSICAL_INDICES if key not in pending}
    refused: list[str] = []
    clashes: list[_precedence.Overlap] = []
    while True:
        final: dict[str, IndexData] = {}
        settled: dict[str, IndexBuild] = {}
        clips: dict[str, list[_precedence.Clip]] = {}
        for key in PRECEDENCE:
            b = pending.get(key)
            if b is None:
                previous = existing.get(key)
                if previous is not None:
                    final[key] = previous
                continue
            data, clips[key] = _precedence.clip(key, b.data, dict(final))
            final[key] = data
            meta = {
                **b.meta,
                "events_count": len(data.events),
                "precedence_clipped_spans": len(clips[key]),
                "precedence_clipped_days": sum(c.days(today) for c in clips[key]),
            }
            settled[key] = replace(b, data=data, meta=meta)
        clash = [o for o in _precedence.overlaps(final) if o.first in pending or o.second in pending]
        if not clash:
            break
        clashes += clash
        culprits = sorted({o.first if o.first in pending else o.second for o in clash})
        log.error("A ticker in two indices on the same day; refusing {}: {}", culprits, clash[0].describe())
        refused += culprits
        if not keep_going:
            return [], refused, _render_precedence(clips, clashes, refused, today)
        for key in culprits:
            pending.pop(key)
            existing[key] = _existing_index(dest, key)
    kept = [settled[b.key] for b in built if b.key in settled]
    return kept, refused, _render_precedence(clips, clashes, refused, today)


def _existing_index(dest: Destination, key: str) -> IndexData | None:
    """The files ``dest`` holds for ``key`` (None when it has none)."""
    if not all((dest.data_dir / name).is_file() for name in index_files(key)):
        return None
    return read_index(key, lambda name: (dest.data_dir / name).open(encoding="utf-8"))


def _render_precedence(
    clips: dict[str, list[_precedence.Clip]],
    clashes: list[_precedence.Overlap],
    refused: list[str],
    today: dt.date,
) -> str:
    order = " > ".join(PRECEDENCE)
    lines = [
        "# index precedence",
        "",
        f"A day a ticker is listed in two indices goes to the larger one ({order}; DESIGN.md §11).",
    ]
    for key, cl in clips.items():
        days = sum(c.days(today) for c in cl)
        lines += ["", f"## {key}: {len(cl)} spans, {days} member-days given to a larger index", ""]
        for c in sorted(cl, key=lambda c: (c.start, c.ticker)):
            last = f"{c.end - dt.timedelta(days=1)}" if c.end else "onwards"
            n = c.days(today)
            lines.append(f"- {c.ticker} {c.start} → {last} ({n} day{'s' if n != 1 else ''}) to {c.to}")
    if clashes:
        lines += ["", f"## Refused: {', '.join(refused)} (a ticker in two indices on the same day)", ""]
        lines += [f"- {o.describe()}" for o in clashes]
    return "\n".join(lines) + "\n"


def refresh(cache_dir: Path, *, sources: Sources | None = None, inputs: Inputs | None = None) -> None:
    """Rebuild every index into ``cache_dir`` (what ``pitindex.update()`` runs).

    Starts from the shipped inputs and the live sources unless given
    others. All or nothing: when an index fails, the cache is left as it
    was and ``RuntimeError`` names the failures and the build log.
    """
    dest = Destination.cache(cache_dir)
    failed = run(PHYSICAL_INDICES, sources or LiveSources(), inputs or Inputs.load(shipped_inputs()), dest)
    if failed:
        raise RuntimeError(
            f"Could not rebuild {', '.join(failed)}; the cache was left as it was. See {dest.log_path}."
        )

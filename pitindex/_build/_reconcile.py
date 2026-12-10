"""Reconciliation between the seed snapshot and the Wikipedia change log.

Algorithm
---------
1. Start with the seed roster at ``start_date``.
2. Sort all change events chronologically and apply them, one by one.
3. At each step, validate the event:
     - 'added' on a ticker already in the roster -> structural anomaly
     - 'removed' on a ticker not in the roster -> structural anomaly
4. After applying every event, compare the resulting set against the
   *current* Wikipedia roster (as of build time).
5. Any leftover diff implies missing or spurious events. Generate
   "synthetic" events to close the gap and record them in the build log,
   so a downstream consumer can reproduce the exact roster Wikipedia
   shows today.
6. If the magnitude of anomalies exceeds ``max_diff_ratio``, raise so the
   build fails loudly rather than shipping silently-corrupt data.

The output is:
- A reconciled, deduplicated, chronologically-sorted list of events that,
  applied to the seed, *exactly* reproduces today's Wikipedia roster.
- A structured report (dict) summarizing all anomalies and synthetic
  fixes for the build log.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from loguru import logger as log

from .._dataset import Event, apply, event_order, is_ticker

from ._wiki import ChangeEvent, Constituent


@dataclass
class ReconciliationReport:
    start_date: str
    end_date: str
    seed_size: int
    current_size: int
    final_size_after_events: int
    invalid_add_existing: list[dict] = field(default_factory=list)
    invalid_remove_missing: list[dict] = field(default_factory=list)
    renames_applied: int = 0
    renames_skipped: int = 0  # old ticker not in this index's roster: expected no-op
    fill_noops: int = 0  # revision-diff fills landing on already-consistent state: benign
    missing_from_walk: list[str] = field(default_factory=list)  # in current but walk lost them
    extra_from_walk: list[str] = field(default_factory=list)  # walk has them, current doesn't
    synthetic_events_added: int = 0
    diff_ratio: float = 0.0


def reconcile(
    seed_roster: set[str],
    start_date: dt.date,
    events: list[ChangeEvent],
    current: list[Constituent],
    *,
    end_date: dt.date | None = None,
    max_diff_ratio: float = 0.05,
) -> tuple[list[Event], ReconciliationReport]:
    end_date = end_date or dt.date.today()
    current_set = {c.ticker for c in current}

    # Filter to events within the window we care about
    in_window = sorted(
        (e for e in events if start_date.isoformat() <= e.date <= end_date.isoformat()),
        key=event_order,
    )
    _refuse_non_tickers(seed_roster, in_window)

    roster = set(seed_roster)
    report = ReconciliationReport(
        start_date=start_date.isoformat(),
        end_date=end_date.isoformat(),
        seed_size=len(seed_roster),
        current_size=len(current_set),
        final_size_after_events=0,
    )

    cleaned: list[Event] = []
    # Last applied event per ticker: quoted next to an anomaly, so a
    # duplicate shows both copies in the report.
    last_applied: dict[str, ChangeEvent] = {}
    for ev in in_window:
        if ev.action == "renamed":
            # Atomic: fires only in the index whose roster holds the old
            # ticker; a silent no-op elsewhere (NOT an anomaly — the
            # renames file is global across indices, see DESIGN.md §4).
            if ev.ticker not in roster or not ev.new_ticker:
                report.renames_skipped += 1
                continue
            apply(roster, "removed", ev.ticker)
            apply(roster, "added", ev.new_ticker)
            last_applied[ev.ticker] = last_applied[ev.new_ticker] = ev
            report.renames_applied += 1
            # Emit as a removed/added pair: the shipped log has no renames.
            suffix = f": {ev.reason}" if ev.reason else ""
            day = dt.date.fromisoformat(ev.date)
            cleaned.append(Event(day, "removed", ev.ticker, ev.name, f"rename → {ev.new_ticker}{suffix}"))
            cleaned.append(Event(day, "added", ev.new_ticker, ev.name, f"rename ← {ev.ticker}{suffix}"))
            continue
        if ev.action not in {"added", "removed"}:
            log.warning("Unknown action {!r} at {}, skipping", ev.action, ev.date)
            continue
        if not apply(roster, ev.action, ev.ticker):
            # Skipped: keeping it would inflate (or hollow out) the roster.
            # A fill confirming state the walk already holds is the expected
            # consequence of wiki-page lag, not an anomaly.
            if ev.origin == "fill":
                report.fill_noops += 1
            elif ev.action == "added":
                report.invalid_add_existing.append(_anomaly(ev, last_applied.get(ev.ticker)))
            else:
                report.invalid_remove_missing.append(_anomaly(ev, last_applied.get(ev.ticker)))
            continue
        last_applied[ev.ticker] = ev
        cleaned.append(Event(dt.date.fromisoformat(ev.date), ev.action, ev.ticker, ev.name, ev.reason))

    report.final_size_after_events = len(roster)

    # Diff vs. ground truth
    missing = sorted(current_set - roster)  # current has, walk lost
    extra = sorted(roster - current_set)  # walk has, current doesn't

    report.missing_from_walk = missing
    report.extra_from_walk = extra

    # Synthetic fixes:
    #   * For tickers missing from the walk: insert an 'added' event at start_date
    #     (we know they're current and the seed didn't have them; treat as
    #     pre-window admissions).
    #   * For tickers extra in the walk: insert a 'removed' event at end_date
    #     (we know they were members at some point and aren't anymore).

    # Map tickers to names from current roster for nicer output
    name_by_ticker = {c.ticker: c.name for c in current}

    for t in missing:
        cleaned.append(
            Event(
                start_date,
                "added",
                t,
                name_by_ticker.get(t),
                "reconciliation: present in current roster, absent from event walk",
            )
        )
        report.synthetic_events_added += 1
    for t in extra:
        cleaned.append(
            Event(
                end_date,
                "removed",
                t,
                None,
                "reconciliation: absent from current roster, present after event walk",
            )
        )
        report.synthetic_events_added += 1

    cleaned.sort(key=event_order)

    # Diff ratio against current roster
    diff_n = len(missing) + len(extra) + len(report.invalid_add_existing) + len(report.invalid_remove_missing)
    report.diff_ratio = diff_n / max(len(current_set), 1)

    if report.diff_ratio > max_diff_ratio:
        raise ReconciliationError(
            f"Reconciliation diff ratio {report.diff_ratio:.1%} exceeds threshold "
            f"{max_diff_ratio:.0%}. See report for details.",
            report=report,
        )

    return cleaned, report


def _refuse_non_tickers(seed_roster: set[str], events: list[ChangeEvent]) -> None:
    """Fail the build when a handle that is not a ticker would reach the shipped log.

    The parsers drop or skip malformed cells, but the committed revision
    baselines and the curated CSVs never pass through them (pitindex#2:
    'TEMPLATE:INVESTORS EXCHANGE LINK' and 'INDUSTRIALS' sat in the sp400
    baseline for years).
    """
    bad = [f"seed {t!r}" for t in sorted(seed_roster) if not is_ticker(t)]
    for ev in events:
        for handle in (ev.ticker, ev.new_ticker):
            if handle is not None and not is_ticker(handle):
                bad.append(f"{ev.date} {ev.action} {handle!r} ({_describe(ev)})")
    if bad:
        raise ValueError(f"{len(bad)} handle(s) that are not tickers: " + "; ".join(bad))


def _describe(ev: ChangeEvent) -> str:
    return ev.source or ev.reason or ev.origin or "?"


def _anomaly(ev: ChangeEvent, prior: ChangeEvent | None) -> dict:
    out = {"date": ev.date, "ticker": ev.ticker, "source": _describe(ev)}
    if prior is not None:
        out["prior"] = f"{prior.date} {prior.action}: {_describe(prior)}"
    return out


def _render_anomaly(x: dict) -> list[str]:
    lines = [f"- {x['date']}  {x['ticker']}"]
    if x.get("source"):
        lines.append(f"  - this event: `{x['source']}`")
    if x.get("prior"):
        lines.append(f"  - last applied: `{x['prior']}`")
    return lines


class ReconciliationError(RuntimeError):
    def __init__(self, message: str, *, report: ReconciliationReport):
        super().__init__(message)
        self.report = report


def render_report_md(report: ReconciliationReport) -> str:
    lines = [
        "# Reconciliation Report",
        "",
        f"- Window: **{report.start_date} → {report.end_date}**",
        f"- Seed roster size: **{report.seed_size}**",
        f"- Current Wikipedia roster size: **{report.current_size}**",
        f"- Roster size after walking events: **{report.final_size_after_events}**",
        f"- Diff ratio vs. current: **{report.diff_ratio:.2%}**",
        f"- Synthetic events inserted: **{report.synthetic_events_added}**",
        f"- Renames applied / skipped (other-index no-ops): **{report.renames_applied} / {report.renames_skipped}**",
        f"- Fill no-ops (revision-diff events on already-consistent state): **{report.fill_noops}**",
        "",
        f"## Invalid 'added' on existing ticker ({len(report.invalid_add_existing)})",
        "",
    ]
    for x in report.invalid_add_existing:
        lines += _render_anomaly(x)
    lines += [
        "",
        f"## Invalid 'removed' on missing ticker ({len(report.invalid_remove_missing)})",
        "",
    ]
    for x in report.invalid_remove_missing:
        lines += _render_anomaly(x)
    lines += [
        "",
        f"## Missing from event walk (synthetic add at start_date) ({len(report.missing_from_walk)})",
        "",
        ", ".join(report.missing_from_walk) or "_none_",
        "",
        f"## Extra from event walk (synthetic remove at end_date) ({len(report.extra_from_walk)})",
        "",
        ", ".join(report.extra_from_walk) or "_none_",
        "",
    ]
    return "\n".join(lines)


__all__ = [
    "ReconciliationError",
    "ReconciliationReport",
    "reconcile",
    "render_report_md",
]

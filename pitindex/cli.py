"""CLI entry points for pitindex.

Mirrors the shape of ``pitedgar``'s CLI: a Click group with one
sub-command per pipeline stage / query mode, ``--format`` flag on
read-style commands to switch between table / JSON / CSV output.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Literal

import click
import pandas as pd
from loguru import logger

from . import (
    __version__,
    get_constituents,
    get_constituents_history,
    info,
    update,
)
from ._api import _import_build
from ._registry import ALL_INDICES, PHYSICAL_INDICES

OutputFormat = Literal["table", "json", "csv"]

_index_option = click.option(
    "--index",
    "index",
    type=click.Choice(list(ALL_INDICES)),
    default="sp500",
    show_default=True,
    help="Which index to query (sp1500 = composite of the other three).",
)


def _emit(df: pd.DataFrame, fmt: str) -> None:
    if fmt == "json":
        click.echo(df.to_json(orient="records", date_format="iso"))
    elif fmt == "csv":
        df.to_csv(sys.stdout, index=False)
    else:  # table
        with pd.option_context("display.max_rows", None, "display.max_columns", None, "display.width", 200):
            click.echo(df.to_string(index=False))


@click.group()
@click.version_option(__version__, prog_name="pitindex")
def cli() -> None:
    """pitindex — point-in-time index constituents from free public sources."""


@cli.command("info")
@_index_option
@click.option(
    "--format",
    "fmt",
    type=click.Choice(["json", "table"]),
    default="table",
    show_default=True,
)
def cmd_info(index: str, fmt: str) -> None:
    """Show metadata about the loaded dataset (build time, sources, staleness)."""
    payload = info(index=index)
    if fmt == "json":
        click.echo(json.dumps(payload, indent=2, default=str))
        return
    width = max(len(k) for k in payload)
    for k, v in payload.items():
        click.echo(f"{k.ljust(width)}  {v}")


@cli.command("get")
@_index_option
@click.option(
    "--as-of",
    "as_of",
    required=True,
    help="Date in YYYY-MM-DD format.",
)
@click.option(
    "--format",
    "fmt",
    type=click.Choice(["table", "json", "csv"]),
    default="table",
    show_default=True,
)
@click.option(
    "--tickers-only",
    is_flag=True,
    default=False,
    help="Print just the ticker symbols, one per line.",
)
def cmd_get(index: str, as_of: str, fmt: str, tickers_only: bool) -> None:
    """Print the index membership at AS_OF."""
    try:
        df = get_constituents(as_of, index=index)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    if tickers_only:
        for t in df["ticker"]:
            click.echo(t)
        return
    _emit(df, fmt)


@cli.command("history")
@_index_option
@click.option("--start", required=True, help="Start date YYYY-MM-DD.")
@click.option("--end", required=True, help="End date YYYY-MM-DD.")
@click.option(
    "--format",
    "fmt",
    type=click.Choice(["table", "json", "csv"]),
    default="csv",
    show_default=True,
)
def cmd_history(index: str, start: str, end: str, fmt: str) -> None:
    """Print one membership snapshot per change date in [START, END]."""
    try:
        df = get_constituents_history(start, end, index=index)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(df, fmt)


@cli.command("update")
@click.option("--force", is_flag=True, default=False, help="Bypass the 24h cache freshness check.")
def cmd_update(force: bool) -> None:
    """Rebuild the local data cache from upstream sources."""
    _setup_logging(verbose=False)
    try:
        meta = update(force=force)
    except RuntimeError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Cache refreshed. Build timestamp: {meta.get('build_timestamp_utc')}")
    click.echo(f"Roster size: {meta.get('current_size')}, events: {meta.get('events_count')}")


@cli.command("build")
@click.option(
    "--index",
    "index",
    type=click.Choice(["all", *PHYSICAL_INDICES]),
    default="all",
    show_default=True,
    help="Which index to (re)build.",
)
@click.option(
    "--max-diff-ratio", type=float, default=0.05, show_default=True, help="Reconciliation tolerance."
)
@click.option(
    "--keep-going",
    is_flag=True,
    default=False,
    help="When an index fails, still commit the others; it keeps its previous data.",
)
@click.option(
    "--repo",
    type=click.Path(file_okay=False, path_type=Path),
    default=".",
    show_default=True,
    help="The repository checkout to rebuild.",
)
@click.option("-v", "--verbose", is_flag=True, default=False)
@click.pass_context
def cmd_build(
    ctx: click.Context, index: str, max_diff_ratio: float, keep_going: bool, repo: Path, verbose: bool
) -> None:
    """Rebuild a repository checkout's dataset from the live upstream sources.

    Writes ``pitindex/data/`` and, under ``data/``, the revision baselines
    and ``build_log.md`` — only once the reconciliation gates have passed —
    so the result is committable. Exits 2 when an index fails (see the
    build log). To refresh your own copy of the data, use
    ``pitindex update``.
    """
    try:
        build = _import_build()
    except RuntimeError as exc:  # pragma: no cover - exercised only without the build extra
        raise click.ClickException(str(exc)) from exc
    root = repo.resolve()
    try:
        dest = build.Destination.checkout(root)
    except ValueError as exc:
        raise click.ClickException(
            f"{exc} Run it from the repository root or pass --repo; `pitindex update` refreshes your local data."
        ) from exc
    _setup_logging(verbose)
    failed = build.run(
        list(PHYSICAL_INDICES) if index == "all" else [index],
        build.LiveSources(),
        build.Inputs.load(root / "data"),
        dest,
        keep_going=keep_going,
        max_diff_ratio=max_diff_ratio,
    )
    if failed:
        kept = "kept their previous data" if keep_going else "nothing was written"
        click.echo(f"Build incomplete: {', '.join(failed)} failed, {kept}. See {dest.log_path}.", err=True)
        ctx.exit(2)


_LOG_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss}</green> "
    "<level>{level:<7}</level> "
    "<cyan>{name}</cyan> :: <level>{message}</level>"
)


def _setup_logging(verbose: bool) -> None:
    logger.remove()
    logger.add(sys.stderr, format=_LOG_FORMAT, level="DEBUG" if verbose else "INFO", colorize=True)


if __name__ == "__main__":  # pragma: no cover
    cli()

"""Tests for the Click CLI."""

from __future__ import annotations

import json

from click.testing import CliRunner

from pitindex.cli import cli


def test_cli_help():
    r = CliRunner().invoke(cli, ["--help"])
    assert r.exit_code == 0
    assert "pitindex" in r.output


def test_cli_version():
    r = CliRunner().invoke(cli, ["--version"])
    assert r.exit_code == 0


def test_cli_info_table():
    r = CliRunner().invoke(cli, ["info"])
    assert r.exit_code == 0
    assert "build_timestamp_utc" in r.output
    assert "current_size" in r.output


def test_cli_info_json():
    r = CliRunner().invoke(cli, ["info", "--format", "json"])
    assert r.exit_code == 0
    payload = json.loads(r.output)
    assert payload["current_size"] > 450
    assert "build_timestamp_utc" in payload


def test_cli_get_table():
    r = CliRunner().invoke(cli, ["get", "--as-of", "2020-12-22"])
    assert r.exit_code == 0
    assert "TSLA" in r.output
    assert "AAPL" in r.output


def test_cli_get_tickers_only():
    r = CliRunner().invoke(cli, ["get", "--as-of", "2020-12-22", "--tickers-only"])
    assert r.exit_code == 0
    tickers = r.output.strip().split("\n")
    assert "TSLA" in tickers
    assert "AAPL" in tickers
    assert len(tickers) > 450


def test_cli_get_csv():
    r = CliRunner().invoke(cli, ["get", "--as-of", "2020-12-22", "--format", "csv"])
    assert r.exit_code == 0
    lines = r.output.strip().split("\n")
    assert lines[0].startswith("ticker,name,cik,gics_sector,gics_sub_industry")


def test_cli_get_json():
    r = CliRunner().invoke(cli, ["get", "--as-of", "2020-12-22", "--format", "json"])
    assert r.exit_code == 0
    payload = json.loads(r.output)
    assert any(row["ticker"] == "TSLA" for row in payload)


def test_cli_get_rejects_future_date():
    r = CliRunner().invoke(cli, ["get", "--as-of", "2099-12-31"])
    assert r.exit_code != 0
    assert "future" in r.output.lower()


def test_cli_history_csv():
    r = CliRunner().invoke(cli, ["history", "--start", "2020-12-01", "--end", "2020-12-31"])
    assert r.exit_code == 0
    lines = r.output.strip().split("\n")
    assert lines[0].startswith("as_of,ticker,name,cik,gics_sector,gics_sub_industry")


def test_cli_history_rejects_inverted_window():
    r = CliRunner().invoke(cli, ["history", "--start", "2020-12-31", "--end", "2020-01-01"])
    assert r.exit_code != 0


def test_cli_subcommands_listed():
    r = CliRunner().invoke(cli, ["--help"])
    for cmd in ("info", "get", "history", "update", "build"):
        assert cmd in r.output


# --- pitindex build: the entrypoint of the weekly refresh -----------------------


def _checkout(tmp_path, monkeypatch, *, broken: str | None = None):
    """A repository checkout whose live sources are the offline test worlds."""
    import pitindex._build
    from tests.test_build import _all_worlds, _break_gate

    sources, inputs = _all_worlds()
    if broken:
        _break_gate(sources, broken)
    (tmp_path / "pitindex" / "data").mkdir(parents=True)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "ticker_renames.csv").write_text("date,old_ticker,new_ticker,reason\n")
    inputs.baselines["sp600"].save(tmp_path / "data", "sp600")
    monkeypatch.setattr(pitindex._build, "LiveSources", lambda: sources)
    return tmp_path


def test_cli_build_rebuilds_the_checkout(tmp_path, monkeypatch):
    repo = _checkout(tmp_path, monkeypatch)
    r = CliRunner().invoke(cli, ["build", "--repo", str(repo)])
    assert r.exit_code == 0, r.output
    meta = json.loads((repo / "pitindex" / "data" / "build_metadata.json").read_text())
    assert set(meta["indices"]) == {"sp500", "sp400", "sp600"}
    assert (repo / "data" / "sp400_revision_state.json").exists()
    assert (repo / "data" / "build_log.md").exists()


def test_cli_build_exits_2_and_keeps_the_failed_index(tmp_path, monkeypatch):
    """The weekly refresh commits what built and goes red on exit code 2."""
    repo = _checkout(tmp_path, monkeypatch, broken="sp400")
    r = CliRunner().invoke(cli, ["build", "--repo", str(repo), "--keep-going"])
    assert r.exit_code == 2
    assert "sp400 failed" in r.output
    data = repo / "pitindex" / "data"
    assert (data / "sp500_changes.csv").exists()
    assert not (data / "sp400_changes.csv").exists()
    assert not (repo / "data" / "sp400_revision_state.json").exists()


def test_cli_build_refuses_a_directory_that_is_not_a_checkout(tmp_path):
    r = CliRunner().invoke(cli, ["build", "--repo", str(tmp_path)])
    assert r.exit_code == 1
    assert "not a pitindex checkout" in r.output
    assert "pitindex update" in r.output
    assert list(tmp_path.iterdir()) == []

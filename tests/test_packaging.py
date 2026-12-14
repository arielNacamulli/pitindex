"""What an installed package can and cannot do (unit, offline)."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import pitindex
from pitindex._build import Inputs, shipped_inputs
from pitindex._registry import SPECS

REPO = Path(__file__).resolve().parent.parent


def test_queries_import_no_build_dependency():
    code = (
        "import sys, pitindex; pitindex.get_constituents('2023-06-30', index='sp1500'); "
        "print(sorted(m for m in ('requests', 'bs4', 'lxml', 'pitindex._build') if m in sys.modules))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd=REPO)
    assert out.stdout.strip() == "[]"


def test_update_without_the_build_extra_says_how_to_get_it(monkeypatch):
    for name in [m for m in sys.modules if m == "pitindex._build" or m.startswith("pitindex._build.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.delattr(pitindex, "_build", raising=False)
    monkeypatch.setitem(sys.modules, "requests", None)
    with pytest.raises(RuntimeError, match=r"pip install 'pitindex\[build\]'"):
        pitindex.update(force=True)


def _build_inputs() -> list[str]:
    """Every file under data/ the build reads, per the index list."""
    names = ["ticker_renames.csv", "manual_events.csv", "dropped_events.csv"]
    for key, spec in SPECS.items():
        if spec.seed_strategy == "wiki_revision":
            names += [f"{key}_revision_events.csv", f"{key}_revision_state.json"]
    return names


def test_the_wheel_ships_the_build_inputs():
    """update() from a pip install resumes from the baselines it was released with."""
    hatch = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["hatch"]["build"]["targets"]
    forced = hatch["wheel"]["force-include"]
    for name in _build_inputs():
        assert forced.get(f"data/{name}") == f"pitindex/_build/inputs/{name}"
        assert (REPO / "data" / name).is_file()
    # python -m build makes the wheel from the sdist: it must carry them too.
    assert "data/**" in hatch["sdist"]["include"]


def test_a_checkout_builds_from_its_own_data_dir():
    assert shipped_inputs() == REPO / "data"
    assert set(Inputs.load(shipped_inputs()).baselines) == {"sp400", "sp600"}

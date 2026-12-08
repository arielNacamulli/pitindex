"""Where the runtime finds the data files.

Data files are bundled inside the wheel under ``pitindex/data/``. We
read them via :mod:`importlib.resources` so the library works correctly
when installed from a wheel, an editable install, or a zip archive.

A user-level cache directory (``~/.cache/pitindex``) takes precedence
when present — that is how :func:`pitindex.update` injects fresher data
between releases. What the files contain is :mod:`pitindex._dataset`'s
business.
"""

from __future__ import annotations

import json
import os
from importlib import resources
from pathlib import Path
from typing import IO

from ._dataset import METADATA_FILE, IndexData, read_index

PACKAGE_DATA = "pitindex.data"
USER_CACHE = Path(os.environ.get("PITINDEX_CACHE_DIR") or Path.home() / ".cache" / "pitindex")


def _open_data(name: str) -> IO[str]:
    """Return an open text-mode file for ``name`` from cache or package."""
    cache_path = USER_CACHE / name
    if cache_path.exists():
        return cache_path.open("r", encoding="utf-8")
    return (resources.files(PACKAGE_DATA) / name).open("r", encoding="utf-8")


def load_index(index: str = "sp500") -> IndexData:
    return read_index(index, _open_data)


def load_metadata() -> dict:
    with _open_data(METADATA_FILE) as f:
        return json.load(f)


__all__ = ["USER_CACHE", "load_index", "load_metadata"]

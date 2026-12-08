"""The build pipeline that produces ``pitindex/data`` (needs the ``[build]`` extra).

Importing this package imports ``requests``, ``beautifulsoup4`` and
``lxml``; the query runtime never does. Entry points: ``pitindex build``
(rebuild a repository checkout, what the weekly refresh runs) and
``pitindex.update()`` (rebuild into the user cache, via :func:`refresh`).
"""

from ._pipeline import (
    Destination,
    IndexBuild,
    Inputs,
    build_index,
    commit,
    is_checkout,
    refresh,
    run,
    shipped_inputs,
)
from ._reconcile import ReconciliationError, ReconciliationReport
from ._sources import LiveSources, Sources
from ._wikirev import RevisionBaseline, RevisionSample

__all__ = [
    "Destination",
    "IndexBuild",
    "Inputs",
    "LiveSources",
    "ReconciliationError",
    "ReconciliationReport",
    "RevisionBaseline",
    "RevisionSample",
    "Sources",
    "build_index",
    "commit",
    "is_checkout",
    "refresh",
    "run",
    "shipped_inputs",
]

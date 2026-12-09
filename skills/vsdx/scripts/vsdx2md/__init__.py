"""Visio → Markdown converter (TASK 032). Body of ``scripts/vsdx2md.py``.

Public surface: :func:`main`, :func:`render` and the :class:`_AppError` subclasses. The other
modules (``package``, ``shapes``, ``graph``, ``diagnostics``, ``emit_md``, ``emit_json``,
``model``) are internal.

The package imports ``_errors`` from ``scripts/``. The ``scripts/`` directory is put on
``sys.path`` here as well as in the shim, so tests and ``-c`` probes import the package alone.
"""
from __future__ import annotations

import os
import sys

_SCRIPTS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SCRIPTS_ROOT not in sys.path:
    sys.path.insert(0, _SCRIPTS_ROOT)

from .cli import main, render  # noqa: E402  (after the sys.path bootstrap)
from .exceptions import (  # noqa: E402
    BadInput,
    InternalError,
    LegacyOrProtectedFile,
    SelfOverwriteRefused,
    _AppError,
)

__all__ = [
    "main",
    "render",
    "_AppError",
    "BadInput",
    "LegacyOrProtectedFile",
    "SelfOverwriteRefused",
    "InternalError",
]

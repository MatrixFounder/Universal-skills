#!/usr/bin/env python3
"""TASK 032: Convert a Visio drawing (.vsdx/.vsdm) into compact Markdown or JSON.

Thin CLI shim; the body lives in the ``vsdx2md/`` package. Standard library only: it runs
under a bare ``python3`` and needs no virtual environment. See ``--help``.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # scripts/

from vsdx2md import (  # noqa: E402  -- re-exports; the body lives in the package
    BadInput,
    InternalError,
    LegacyOrProtectedFile,
    SelfOverwriteRefused,
    _AppError,
    main,
    render,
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


if __name__ == "__main__":
    sys.exit(main())

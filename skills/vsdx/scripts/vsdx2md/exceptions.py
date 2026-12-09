"""Exception catalogue of the Visio → Markdown converter (TASK 032).

Every domain failure derives from :class:`_AppError` and carries the process exit code in
``CODE``. ``cli.main`` hands ``CODE``, the class name and ``details`` to
``_errors.report_error``, which writes the human line or the ``--json-errors`` envelope.

Catalogue (exit code in parentheses):

* ``BadInput`` (1) — the input is missing, is not a Visio package, breaks a size limit,
  declares a DOCTYPE, or has no pages.
* ``LegacyOrProtectedFile`` (3) — the input is a CFB container: a binary ``.vsd``/``.vss``/
  ``.vst`` file, or a package wrapped by rights management.
* ``SelfOverwriteRefused`` (6) — ``OUTPUT`` or ``OUTPUT.partial`` resolves to ``INPUT``.
* ``InternalError`` (1) — terminal catch-all; the message carries no path.

``cli.main`` also reports an ``OSError`` while writing as type ``OutputWriteFailed`` (1).

Messages name files by basename only: a batch log must not leak the caller's directory layout.
"""
from __future__ import annotations


class _AppError(RuntimeError):
    """Base of every converter error. Subclasses pin ``CODE``."""

    CODE: int = 1

    def __init__(self, message: str, *, details: dict | None = None) -> None:
        super().__init__(message)
        self.error_type = type(self).__name__
        self.details = details or {}


class BadInput(_AppError):
    """The input cannot be read as a Visio drawing package."""

    CODE = 1


class LegacyOrProtectedFile(_AppError):
    """The input is a CFB container: binary Visio or a rights-managed package."""

    CODE = 3


class SelfOverwriteRefused(_AppError):
    """``OUTPUT`` or ``OUTPUT.partial`` resolves to ``INPUT`` after following symlinks."""

    CODE = 6


class InternalError(_AppError):
    """Terminal catch-all. The raw message is redacted to keep paths out of logs."""

    CODE = 1

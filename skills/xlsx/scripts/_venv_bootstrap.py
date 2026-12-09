"""Self-bootstrap a docx-skill CLI into its own ``scripts/.venv``.

Problem this solves
-------------------
``SKILL.md`` tells the agent to run the Python CLIs as ``python3 scripts/X.py``,
but the dependencies live in ``scripts/.venv``. On any host where ``python3`` is
not that venv (pyenv, conda, a bare system Python), every CLI dies with
``ModuleNotFoundError``. This helper makes ``python3 scripts/X.py`` behave like
``./.venv/bin/python scripts/X.py`` by re-execing the process into the venv, and
fails *legibly* ("run: bash scripts/install.sh in the <skill> skill directory")
when the venv is absent.

The re-exec repeats the command line as typed, interpreter options included
(``sys.orig_argv``): ``python3 -I -X utf8 scripts/X.py`` stays isolated and
UTF-8 in the venv interpreter too. ``sys.argv`` has already lost those options.

Without a venv and with a ``requires`` module missing:

* ``--json-errors`` on the command line → one ASCII-only line of the JSON
  envelope that ``_errors.py`` writes (``v``, ``error``, ``code``, ``type``,
  ``details``; type ``MissingDependency``), exit 1;
* otherwise → one ASCII-only line of text, exit 1;
* ``-h`` / ``--help`` on the command line → return, so the caller's argparse
  prints its help. A caller that imports the missing module at module level
  still dies on that import; for that case an ``sys.excepthook`` turns the
  ``ModuleNotFoundError`` into the same one-line message, exit 1. A caller
  that imports its dependencies lazily (``preview.py``) prints its help.

The messages name the installer relative to the skill
(``bash scripts/install.sh``), never by an absolute path.

Design contract
---------------
* **stdlib-only** — it must import under *any* interpreter, before the heavy
  third-party imports it is protecting. No ``PIL`` / ``lxml`` / ``docx`` here,
  and no ``_errors``: the envelope is written here with ``json``.
* **position-independent** — the venv is resolved from the caller's ``__file__``,
  never a hard-coded path or skill name, so each **byte-identical** copy in
  the skills that CLAUDE.md §2 lists finds *that* skill's own
  ``scripts/.venv``.
* **``sys.prefix``, not ``realpath(sys.executable)``** — a venv's ``bin/python``
  is frequently a *symlink to the same base binary* (e.g. pyenv:
  ``.venv/bin/python -> …/pyenv/3.14.4/bin/python3``), so comparing the resolved
  executable paths reports a false "already in venv" and the re-exec never fires.
  ``sys.prefix`` is the venv root only when the venv interpreter is actually
  running, so it is the correct discriminator.

Usage (first executable statement of a CLI entrypoint, before heavy imports)::

    import _venv_bootstrap
    _venv_bootstrap.reexec_into_venv(requires=("PIL",), _file=__file__)

``requires`` names the third-party module the entrypoint needs first (directly or
transitively); it only shapes the venv-absent diagnostic — the re-exec when the
venv exists is unconditional.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys

# Loop-guard sentinel: set just before os.execv so a pathological venv (e.g. a
# tree with .venv/bin/python but no working pyvenv.cfg, which would leave
# sys.prefix unchanged) re-execs at most once instead of forever. It is *consumed*
# (popped from os.environ) on entry so it never leaks to child processes — the guard
# is per-process, not global; a Python-of-Python child must bootstrap itself afresh.
_REEXEC_FLAG = "_VENV_BOOTSTRAP_REEXEC"


def _scripts_root(start: str) -> str:
    """Return the skill's ``scripts/`` dir (holds ``.venv`` and ``install.sh``).

    Resolves from the caller's ``__file__`` and handles both layouts:
    ``scripts/*.py`` (the dir itself) and ``scripts/office/*.py`` (one level up).
    Probes for ``.venv/bin/python`` or the committed ``install.sh`` at each level.
    """
    here = os.path.dirname(os.path.abspath(start))
    for root in (here, os.path.dirname(here)):
        if (os.path.exists(os.path.join(root, ".venv", "bin", "python"))
                or os.path.isfile(os.path.join(root, "install.sh"))):
            return root
    return here


def reexec_into_venv(requires: tuple[str, ...] = (), *, _file: str | None = None) -> None:
    """Re-exec into ``scripts/.venv`` if needed; otherwise fail legibly.

    Behaviour:

    * venv exists and we are **not** running it -> ``os.execv`` into it
      (preserves the command line, interpreter options included, and the
      eventual exit code; no return).
    * venv exists and we **are** it (``sys.prefix`` == the venv) -> return.
    * venv absent and a ``requires`` module is unimportable -> write a one-line
      remediation (or the ``--json-errors`` envelope) to stderr and
      ``raise SystemExit(1)``; with ``-h``/``--help`` return instead (see the
      module docstring).
    * venv absent but all ``requires`` present -> return (deps already available).
    """
    # Consume the loop-guard sentinel: read it AND remove it from os.environ in one step,
    # so a correctly-bootstrapped process does not propagate it to its children (SEC-1).
    already_reexeced = os.environ.pop(_REEXEC_FLAG, None) == "1"
    root = _scripts_root(_file if _file is not None else _caller_file())
    venv_py = os.path.join(root, ".venv", "bin", "python")

    if os.path.exists(venv_py):
        venv_root = os.path.join(root, ".venv")
        in_venv = os.path.realpath(sys.prefix) == os.path.realpath(venv_root)
        if not in_venv and not already_reexeced:
            os.environ[_REEXEC_FLAG] = "1"
            os.execv(venv_py, _reexec_argv(venv_py))  # replaces the process image
        return

    missing = [m for m in requires if importlib.util.find_spec(m) is None]
    if not missing:
        return
    message, details = _remediation(root, missing)
    if _asks_for_help(sys.argv[1:]):
        _explain_failed_import(missing, message, details)
        return
    _report_missing(message, details)
    raise SystemExit(1)


def _reexec_argv(venv_py: str) -> list[str]:
    """``[venv_py, <interpreter options>, <script or -m/-c>, <args>]`` as typed (S-28).

    ``sys.orig_argv`` (3.10+) still holds ``-I``, ``-E``, ``-s``, ``-X utf8``,
    ``-W ...``; ``sys.argv`` does not, so a re-exec from it ran the CLI under a
    different contract than the one the user asked for.
    """
    orig = getattr(sys, "orig_argv", None)
    if orig:
        return [venv_py, *orig[1:]]
    return [venv_py, *sys.argv]


def _asks_for_help(args: list[str]) -> bool:
    """``-h``, ``--help`` or an argparse abbreviation of it, before a ``--``."""
    for arg in args:
        if arg == "--":
            return False
        if arg == "-h" or (len(arg) >= 3 and "--help".startswith(arg)):
            return True
    return False


def _remediation(root: str, missing: list[str]) -> tuple[str, dict]:
    """The one-line message and envelope details; the installer relative to the skill."""
    installer = os.path.basename(root) + "/install.sh"
    skill = os.path.basename(os.path.dirname(root)) or "this"
    message = ("dependencies missing ({}): run: bash {} in the {} skill directory, "
               "then re-run".format(", ".join(missing), installer, skill))
    return message, {"missing": list(missing), "installer": installer, "skill": skill}


def _report_missing(message: str, details: dict) -> None:
    """Write the remediation to stderr: the ``_errors.py`` envelope under ``--json-errors``."""
    if "--json-errors" in sys.argv[1:]:
        envelope = {"v": 1, "error": message, "code": 1, "type": "MissingDependency",
                    "details": details}
        line = json.dumps(envelope, ensure_ascii=True)
    else:
        line = message.encode("ascii", "backslashreplace").decode("ascii")
    sys.stderr.write(line + "\n")
    sys.stderr.flush()


def _explain_failed_import(missing: list[str], message: str, details: dict) -> None:
    """With ``--help`` the caller runs on; if it then dies importing a missing module,
    report that as the remediation instead of a traceback."""
    previous = sys.excepthook

    def hook(exc_type, exc, tb):
        name = getattr(exc, "name", None) or ""
        if issubclass(exc_type, ModuleNotFoundError) and name.split(".")[0] in missing:
            _report_missing(message, details)
            return
        previous(exc_type, exc, tb)

    sys.excepthook = hook


def _caller_file() -> str:
    """``__file__`` of the caller of ``reexec_into_venv`` (frame 2), or this module.

    Entrypoints SHOULD pass ``_file=__file__`` explicitly (more robust); this
    frame-walk fallback exists only so a bare ``reexec_into_venv()`` still
    resolves a sensible root.
    """
    try:
        return sys._getframe(2).f_globals.get("__file__", __file__)
    except Exception:
        return __file__

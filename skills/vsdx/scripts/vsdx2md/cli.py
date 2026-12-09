"""Command line of the Visio → Markdown converter (TASK 032 R7).

``vsdx2md.py INPUT [OUTPUT|-] [--format md|json] [--brief] [--json-errors]``

Exit codes: 0 success · 1 ``BadInput``, ``OutputWriteFailed`` or ``InternalError`` · 2 usage ·
3 ``LegacyOrProtectedFile`` (binary ``.vsd`` or a protected package) · 6 ``SelfOverwriteRefused``.

Output channels:

* stdout carries the document as UTF-8 bytes whatever the caller's locale (D8): a batch run
  pipes it into files or into another program, so it is a machine channel;
* stderr carries one human line per failure, or one ASCII JSON envelope with ``--json-errors``;
* file mode writes ``OUTPUT.partial`` and renames it over ``OUTPUT``, so a failed run never
  leaves a half-written document.

Messages name files by basename only.

``OUTPUT`` is used as given and is never resolved through a link (review S-09). It is refused
when it or ``OUTPUT.partial`` is the same file as ``INPUT`` (exit 6: a link, a hard link, or a
case variant on a case-insensitive file system, F3), when it is a symbolic link or a directory,
and when it names no file (``/``, ``.``, ``..``; F17). ``OUTPUT.partial`` is created with
``O_EXCL``: a stale regular file there is removed first, and anything else there (a FIFO, a
link, a directory, a file with more than one name) is refused, so no run blocks on it or
writes through it (S-16).
"""
from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from pathlib import Path
from typing import BinaryIO, Callable

import _errors

from . import diagnostics, emit_json, emit_md
from .exceptions import BadInput, InternalError, SelfOverwriteRefused, _AppError
from .graph import build_drawing
from .package import display_name, open_drawing

_EXIT_OK = 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="vsdx2md.py",
        description=(
            "TASK 032: Convert a Visio drawing (.vsdx/.vsdm) into compact Markdown or JSON: "
            "a passport of at most 30 lines, then per page the elements, links, containers "
            "and defect warnings."
        ),
        epilog=(
            "Element references are #<Visio shape ID>; vsdx_fragment.py --shapes takes the "
            "same IDs. A binary .vsd file exits 3: re-save it as .vsdx in Visio."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("INPUT", nargs="?", default=None,
                   help="Path to the .vsdx / .vsdm drawing (required).")
    p.add_argument("OUTPUT", nargs="?", default="-",
                   help="Output path, or '-' for stdout (default: stdout).")
    p.add_argument("--format", choices=("md", "json"), default="md",
                   help="md: passport + page sections (default); json: schema vsdx2md/1.")
    p.add_argument("--brief", action="store_true", default=False,
                   help="Markdown only: emit the passport and stop (at most 30 lines).")
    _errors.add_json_errors_argument(p)
    return p


def resolve_input(raw: str) -> tuple[Path, str]:
    """``(resolved INPUT, its display name)``; ``BadInput`` when it cannot be read as a file."""
    name = display_name(Path(raw))
    try:
        input_path = Path(raw).resolve(strict=True)
        regular = input_path.is_file()
    except (OSError, RuntimeError) as exc:      # missing, closed directory, link loop (F19)
        why = "not found" if isinstance(exc, FileNotFoundError) else "cannot be read"
        raise BadInput(f"Input {why}: {name}", details={"filename": name}) from exc
    if not regular:
        raise BadInput(f"{name}: not a regular file", details={"filename": name})
    return input_path, name


def _same_file(path: Path, input_path: Path) -> bool:
    """``path`` names the file ``INPUT`` names: by a link, a hard link or another spelling."""
    try:
        return os.path.samefile(path, input_path)
    except (OSError, ValueError):
        return False


def resolve_output(input_path: Path, raw: str, name: str) -> Path:
    """OUTPUT as given, never resolved through a link; refusals in the module docstring."""
    output_path = Path(raw)
    shown = display_name(output_path)
    if output_path.name in ("", ".", ".."):
        raise BadInput("OUTPUT names no file: give a file name, such as out.md",
                       details={"filename": shown})
    partial = output_path.with_name(output_path.name + ".partial")
    if _same_file(output_path, input_path) or _same_file(partial, input_path):
        raise SelfOverwriteRefused(f"OUTPUT would overwrite INPUT: {name}",
                                   details={"filename": name})
    if output_path.is_symlink():
        raise BadInput(f"OUTPUT is a symbolic link: {shown}", details={"filename": shown})
    if output_path.is_dir():
        raise BadInput(f"OUTPUT is a directory: {shown}", details={"filename": shown})
    output_path.parent.mkdir(parents=True, exist_ok=True)
    return output_path


def _clear_partial(temp: Path, input_path: Path | None) -> None:
    """Remove a stale ``OUTPUT.partial``; refuse anything that is not one (S-16)."""
    try:
        st = os.lstat(temp)
    except FileNotFoundError:
        return
    if input_path is not None and _same_file(temp, input_path):
        name = display_name(input_path)
        raise SelfOverwriteRefused(f"OUTPUT would overwrite INPUT: {name}",
                                   details={"filename": name})
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        shown = display_name(temp)
        raise BadInput(f"{shown} exists and is not a stale partial file; remove it first",
                       details={"filename": shown})
    os.unlink(temp)


def write_atomic(output_path: Path, write: Callable[[BinaryIO], object],
                 input_path: Path | None = None) -> None:
    """Let ``write`` fill ``OUTPUT.partial``, then ``os.replace`` it over ``OUTPUT`` (R7.6).

    The ``.partial`` file is created with ``O_EXCL | O_NOFOLLOW``: the run never opens a file
    that was there before, so it neither truncates a linked file nor blocks on a FIFO. A
    failure removes the ``.partial`` file this run created, and nothing else. Two concurrent
    runs with the same ``OUTPUT`` are not supported: they share the ``.partial`` name.
    """
    temp = output_path.with_name(output_path.name + ".partial")
    _clear_partial(temp, input_path)
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
             | getattr(os, "O_BINARY", 0))
    fd = os.open(temp, flags, 0o666)
    try:
        mine = os.fstat(fd)
    except BaseException:
        os.close(fd)
        os.unlink(temp)                     # O_EXCL: the file is the one this run created
        raise
    try:
        with open(fd, "wb") as fp:
            write(fp)
        os.replace(temp, output_path)
    except BaseException:
        try:
            if os.path.samestat(os.lstat(temp), mine):
                os.unlink(temp)
        except OSError:
            pass
        raise


def _resolve_paths(args: argparse.Namespace) -> tuple[Path, Path | None]:
    """Return ``(input, output)``; ``output`` is ``None`` for stdout."""
    input_path, name = resolve_input(args.INPUT)
    if args.OUTPUT is None or args.OUTPUT == "-":
        return input_path, None
    return input_path, resolve_output(input_path, args.OUTPUT, name)


def render(input_path: Path, fmt: str = "md", brief: bool = False) -> str:
    """Read the drawing and return the document text (the programmatic API)."""
    pkg, document_part = open_drawing(input_path)
    try:
        drawing = diagnostics.annotate(build_drawing(pkg, document_part))
    finally:
        pkg.close()
    if fmt == "json":
        # RFC 8259 has no NaN or Infinity: a non-finite number is an internal error, never
        # a document that a JSON parser refuses.
        return json.dumps(emit_json.to_dict(drawing), ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")) + "\n"
    return emit_md.render(drawing, brief=brief)


def _write_file(output_path: Path, text: str, input_path: Path) -> None:
    """The document as UTF-8 with ``\\n`` line ends, written atomically."""
    write_atomic(output_path, lambda fp: fp.write(text.encode("utf-8")), input_path)


def main(argv: list[str] | None = None) -> int:
    """Entry point. Every failure goes through ``_errors.report_error``."""
    _errors.install_human_channel()
    parser = build_parser()
    args = parser.parse_args(argv)
    json_mode = bool(args.json_errors)
    if args.INPUT is None:
        parser.error("INPUT is required (path to a .vsdx/.vsdm drawing)")
    if args.brief and args.format == "json":
        parser.error("--brief applies to --format md only")
    try:
        input_path, output_path = _resolve_paths(args)
        text = render(input_path, args.format, args.brief)
        if output_path is None:
            _errors.write_text_stdout(text, newline=False)
        else:
            _write_file(output_path, text, input_path)
        return _EXIT_OK
    except _AppError as exc:
        return _errors.report_error(str(exc), code=exc.CODE, error_type=exc.error_type,
                                    details=exc.details, json_mode=json_mode, stream=sys.stderr)
    except BrokenPipeError:
        _errors.abandon_stdout()
        return _errors.report_error(
            "stdout closed before the output was fully written (broken pipe)",
            code=1, error_type="OutputWriteFailed", details={"path": "stdout"},
            json_mode=json_mode, stream=sys.stderr)
    except OSError as exc:
        name = display_name(Path(os.fsdecode(exc.filename))) if exc.filename else ""
        return _errors.report_error(
            f"I/O error{': ' + name if name else ''}: {exc.strerror or type(exc).__name__}",
            code=1, error_type="OutputWriteFailed", details={"filename": name},
            json_mode=json_mode, stream=sys.stderr)
    except Exception as exc:  # noqa: BLE001 - terminal catch-all; the message carries no path
        return _errors.report_error(f"Internal error: {type(exc).__name__}",
                                    code=InternalError.CODE, error_type="InternalError",
                                    json_mode=json_mode, stream=sys.stderr)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

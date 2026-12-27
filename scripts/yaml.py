#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["ruamel.yaml>=0.18"]
# ///
"""yaml.py - format YAML files consistently, keeping comments intact.

Defaults match Home Assistant style: 2-space mappings, list dashes indented
under their key.

    key:
      - item

Usage:
    yaml.py configuration.yaml          # format in place
    yaml.py --check config/             # exit 1 if anything needs formatting
    yaml.py --diff config/              # show what would change, write nothing
    cat file.yaml | yaml.py -           # stdin -> stdout (editor integration)

Exit codes: 0 ok, 1 files need formatting (--check), 2 errors (bad YAML, I/O).

Notes:
  * Uses ruamel.yaml's round-trip mode, so comments, key order, quote style and
    custom tags (!include, !secret, !env_var ...) are preserved.
  * Duplicate keys are treated as errors, not silently merged.
  * A file is only rewritten if the result is valid YAML and formatting it a
    second time changes nothing (idempotent). Otherwise it is left untouched.
  * Comment-only and empty files are never touched.
"""

from __future__ import annotations

import argparse
import difflib
import io
import os
import shutil
import sys
import tempfile
from pathlib import Path

try:
    from ruamel.yaml import YAML
    from ruamel.yaml.error import YAMLError
except ImportError:
    sys.exit("ruamel.yaml is required: pip install ruamel.yaml  (or: uv run yaml.py ...)")

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache",
    ".storage", ".cloud", ".idea", ".vscode",
}
EXTENSIONS = {".yaml", ".yml"}


# --------------------------------------------------------------------------- #
# Output. Everything printed goes through report(), so this is the one place  #
# to swap in your boxprint module if you want the toolkit's usual look.       #
# --------------------------------------------------------------------------- #
def report(status: str, path: str, detail: str = "") -> None:
    line = f"{status:<10} {path}"
    if detail:
        line += f"  ({detail})"
    print(line, file=sys.stderr)


# --------------------------------------------------------------------------- #
# Formatting                                                                  #
# --------------------------------------------------------------------------- #
def _starts_with_doc_marker(text: str) -> bool:
    """True if the first meaningful line is '---' (so we keep it)."""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        return stripped.startswith("---")
    return False


def _make_yaml(text: str, indent: int, width: int, flush_seq: bool) -> YAML:
    yaml = YAML()  # round-trip loader/dumper
    yaml.preserve_quotes = True
    yaml.width = width
    if flush_seq:
        yaml.indent(mapping=indent, sequence=indent, offset=0)
    else:
        yaml.indent(mapping=indent, sequence=indent + 2, offset=indent)
    yaml.explicit_start = _starts_with_doc_marker(text)
    return yaml


def format_text(text: str, indent: int, width: int, flush_seq: bool) -> str:
    """Return formatted text. Raises YAMLError on invalid input."""
    yaml = _make_yaml(text, indent, width, flush_seq)
    docs = list(yaml.load_all(text))

    # Empty or comment-only file: leave exactly as it is.
    if not any(doc is not None for doc in docs):
        return text

    buf = io.StringIO()
    yaml.dump_all(docs, buf)
    out = buf.getvalue().rstrip("\n") + "\n"
    return out


def safe_format(text: str, indent: int, width: int, flush_seq: bool) -> str:
    """format_text plus safety checks: output must re-parse and be stable."""
    once = format_text(text, indent, width, flush_seq)
    twice = format_text(once, indent, width, flush_seq)  # also proves it re-parses
    if once != twice:
        raise ValueError("formatting is not stable (second pass changed the output)")
    return once


# --------------------------------------------------------------------------- #
# Files                                                                       #
# --------------------------------------------------------------------------- #
def iter_files(paths: list[str]):
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
                for name in sorted(files):
                    if Path(name).suffix.lower() in EXTENSIONS:
                        yield Path(root) / name
        elif p.is_file():
            yield p
        else:
            report("missing", str(p))


def write_atomic(path: Path, content: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def unified_diff(path: str, before: str, after: str) -> str:
    return "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
        )
    )


# --------------------------------------------------------------------------- #
# CLI                                                                         #
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="yaml",
        description="Format YAML files consistently, preserving comments.",
    )
    ap.add_argument("paths", nargs="+", help="files or directories ('-' for stdin)")
    ap.add_argument("-c", "--check", action="store_true",
                    help="don't write; exit 1 if any file needs formatting")
    ap.add_argument("-d", "--diff", action="store_true",
                    help="don't write; print a unified diff of the changes")
    ap.add_argument("-i", "--indent", type=int, default=2,
                    help="mapping indent width (default: 2)")
    ap.add_argument("-w", "--width", type=int, default=4096,
                    help="line width before wrapping (default: 4096, i.e. effectively off)")
    ap.add_argument("--flush-seq", action="store_true",
                    help="don't indent list dashes under their key (key:\\n- item)")
    ap.add_argument("-q", "--quiet", action="store_true",
                    help="only report files that changed or failed")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    opts = (args.indent, args.width, args.flush_seq)

    # stdin -> stdout mode, for editor integration
    if args.paths == ["-"]:
        text = sys.stdin.read()
        try:
            sys.stdout.write(safe_format(text, *opts))
        except (YAMLError, ValueError) as exc:
            print(f"yaml: {exc}", file=sys.stderr)
            return 2
        return 0

    dry_run = args.check or args.diff
    changed = errors = unchanged = 0

    for path in iter_files(args.paths):
        shown = str(path)
        try:
            before = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            report("error", shown, str(exc).splitlines()[0])
            errors += 1
            continue

        try:
            after = safe_format(before, *opts)
        except (YAMLError, ValueError) as exc:
            first_line = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
            report("error", shown, first_line)
            errors += 1
            continue

        if after == before:
            unchanged += 1
            if not args.quiet:
                report("ok", shown)
            continue

        changed += 1
        if args.diff:
            sys.stdout.write(unified_diff(shown, before, after))
        if dry_run:
            report("would fix", shown)
        else:
            try:
                write_atomic(path, after)
            except OSError as exc:
                report("error", shown, str(exc))
                errors += 1
                changed -= 1
                continue
            report("formatted", shown)

    if not args.quiet or changed or errors:
        print(
            f"{changed} {'would change' if dry_run else 'changed'}, "
            f"{unchanged} unchanged, {errors} errors",
            file=sys.stderr,
        )

    if errors:
        return 2
    if args.check and changed:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
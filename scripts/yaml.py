#!/usr/bin/env python3
# yaml.py — re-indent and tidy YAML files (no dependencies, comments untouched)

import difflib
import os
import re
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from boxprint import box_top, box_bottom, box_line

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache",
    ".storage", ".cloud", ".idea", ".vscode",
}
EXTENSIONS = (".yaml", ".yml")


class FormatError(Exception):
    pass


def _err(lineno, msg):
    return FormatError(f"line {lineno}: {msg}")


# ── scanning helpers ─────────────────────────────────────────────────────────

# value that is nothing but anchors / tags / a comment (structure follows below)
_EMPTY_VALUE = re.compile(r"^(?:[&!]\S*\s*)*(?:#.*)?$")
_PROPS = re.compile(r"^(?:[&!]\S*\s+)+")
_BLOCK_HEADER = re.compile(r"^[|>](?:[+-][1-9]?|[1-9][+-]?)?(?:\s+#.*)?$")


def split_mapping(text):
    """Return the value part if `text` is 'key: value' (or 'key:'), else None."""
    if not text:
        return None
    if text[0] in "\"'":
        q = text[0]
        i = 1
        while i < len(text):
            if q == '"' and text[i] == "\\":
                i += 2
                continue
            if text[i] == q:
                if q == "'" and text[i + 1:i + 2] == "'":
                    i += 2
                    continue
                break
            i += 1
        else:
            return None
        j = i + 1
        while j < len(text) and text[j] in " \t":
            j += 1
        if j < len(text) and text[j] == ":" and (j + 1 == len(text) or text[j + 1] in " \t"):
            return text[j + 1:]
        return None
    if text[0] in "[{":
        return None
    for i, c in enumerate(text):
        if c == "#" and i > 0 and text[i - 1] in " \t":
            return None
        if c == ":" and (i + 1 == len(text) or text[i + 1] in " \t"):
            return text[i + 1:]
    return None


def _scan(s, state):
    """Track open quotes / flow brackets across one line. state = (quote, depth)."""
    mode, depth = state
    prev = ""
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if mode == '"':
            if c == "\\":
                i += 2
                continue
            if c == '"':
                mode = None
                prev = c
        elif mode == "'":
            if c == "'":
                if s[i + 1:i + 2] == "'":
                    i += 2
                    continue
                mode = None
                prev = c
        else:
            if c == "#" and (i == 0 or s[i - 1] in " \t"):
                break
            if depth > 0:
                if c in "\"'" and prev in ("", "[", "{", ",", ":"):
                    mode = c
                elif c in "[{":
                    depth += 1
                elif c in "]}":
                    depth -= 1
            if c not in " \t":
                prev = c
        i += 1
    return mode, depth


def _initial_state(v):
    if v[0] == '"':
        return _scan(v[1:], ('"', 0))
    if v[0] == "'":
        return _scan(v[1:], ("'", 0))
    if v[0] in "[{":
        return _scan(v[1:], (None, 1))
    return (None, 0)


def _is_open(state):
    return state[0] is not None or state[1] > 0


def _rstrip(text):
    """Strip trailing whitespace, except after a backslash: in a double-quoted
    string "\\ " is an escaped space, so that whitespace is data."""
    stripped = text.rstrip()
    return text if stripped.endswith("\\") else stripped


def _match_level(stack, o):
    hits = [lvl for lvl in stack if lvl[0] == o]
    return hits[0][1] if len(hits) == 1 else None


# ── the formatter ────────────────────────────────────────────────────────────

def format_text(text, indent=2, flush_seq=False):
    """Re-indent YAML. Only whitespace is touched; raises FormatError if unsure."""
    bom = text.startswith("\ufeff")
    if bom:
        text = text[1:]
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        return text

    out = []
    stack = []              # levels: [orig_col, new_col, "map" | "seq"]
    have_root = False
    buffer = []             # pending blank lines / comments
    region = None           # open block scalar or multi-line plain scalar
    region_blanks = []
    flow = None             # open multi-line quote or [ { collection
    prev_empty_key = None   # column of the previous line's `key:` if its value was empty
    expect_child = False    # previous line opened a nested block

    def emit_buffer(next_new, next_orig):
        """Write pending blanks/comments. A comment follows the line below it,
        unless it sits at a deeper level that the next line closes."""
        nonlocal buffer
        for item in buffer:
            if item[0] == "blank":
                if out and out[-1] != "":
                    out.append("")
                continue
            _, text_c, level_new, orig_c = item
            if next_new is None:
                ind = level_new if level_new is not None else orig_c
            elif level_new is not None and next_orig is not None and next_orig < orig_c:
                ind = level_new
            else:
                ind = next_new
            out.append(" " * ind + text_c)
        buffer = []

    for lineno, raw in enumerate(text.split("\n"), 1):

        # inside an open quote or flow collection
        if flow is not None:
            if raw.strip() == "":
                out.append("")
                continue
            o = len(raw) - len(raw.lstrip(" "))
            body = _rstrip(raw[o:])
            out.append(" " * max(o + flow["delta"], flow["min"]) + body)
            flow["state"] = _scan(body, flow["state"])
            if not _is_open(flow["state"]):
                flow = None
            continue

        # inside a block scalar or multi-line plain scalar
        if region is not None:
            if raw.strip() == "":
                region_blanks.append(raw)
                continue
            o = len(raw) - len(raw.lstrip(" "))
            body = raw[o:]
            cont = o > region["owner"]
            if region["kind"] == "plain" and body.startswith("#"):
                cont = False
            if cont:
                for b in region_blanks:
                    out.append(b if region["kind"] == "block" else "")
                region_blanks = []
                if region["delta"] is None:  # first line of a block scalar sets its indent
                    region["delta"] = region["target"] - o
                pad = " " * max(o + region["delta"], 0)
                out.append(pad + (body if region["kind"] == "block" else body.rstrip()))
                continue
            if region["keep"]:
                out.extend(region_blanks)
            else:
                buffer.extend(("blank",) for _ in region_blanks)
            region_blanks = []
            region = None

        if raw.strip() == "":
            buffer.append(("blank",))
            continue

        line = _rstrip(raw)
        o = len(line) - len(line.lstrip(" "))
        if line[o] == "\t":
            raise _err(lineno, "tab used for indentation")
        s = line[o:]

        if s.startswith("#"):
            buffer.append(("comment", s, _match_level(stack, o), o))
            continue

        if o == 0 and (s in ("---", "...") or s.startswith(("--- ", "%"))):
            emit_buffer(0, 0)
            out.append(s)
            stack = []
            have_root = False
            prev_empty_key = None
            expect_child = False
            continue

        if s.startswith("? "):
            raise _err(lineno, "complex keys ('? ') are not supported")

        # leading dashes: "- - item" is two nested sequences
        dashes = []
        pos = o
        while pos < len(line) and line[pos] == "-" and (pos + 1 == len(line) or line[pos + 1] in " \t"):
            dashes.append(pos)
            pos += 1
            while pos < len(line) and line[pos] in " \t":
                pos += 1
        rest = line[pos:]
        kind = "seq" if dashes else "map"

        # find where this line sits in the structure
        while stack and stack[-1][0] > o:
            stack.pop()
        if not stack and have_root:
            raise _err(lineno, "indentation is shallower than the document's top level")

        # a value written on its own line below its key (or below a bare "-")
        if not dashes and stack and split_mapping(rest) is None:
            if not (expect_child and o > stack[-1][0]) or _BLOCK_HEADER.match(rest):
                raise _err(lineno, "expected 'key: value'")
            parent = stack[-1]
            new = parent[1] + (2 if parent[2] == "seq" else indent)
            emit_buffer(new, o)
            out.append(" " * new + rest)
            prev_empty_key = None
            expect_child = False
            core = _PROPS.sub("", rest.strip())
            st = _initial_state(core) if core else (None, 0)
            if _is_open(st):
                flow = {"state": st, "delta": new - o,
                        "min": parent[1] + (0 if core[0] in "[{" else 1)}
            elif core and core[0] not in "\"'[{":
                region = {"kind": "plain", "owner": parent[0], "delta": new - o,
                          "target": None, "keep": False}
                region_blanks = []
            continue

        while True:
            if stack and stack[-1][0] == o:
                top = stack[-1]
                if kind == "seq":
                    if top[2] == "seq":
                        new = top[1]
                    elif prev_empty_key == o:
                        new = top[1] if flush_seq else top[1] + indent
                        stack.append([o, new, "seq"])
                    else:
                        raise _err(lineno, "unexpected '-'")
                else:
                    if top[2] == "seq":
                        stack.pop()
                        continue
                    new = top[1]
            else:
                if not stack:
                    new = 0
                else:
                    if not expect_child:
                        raise _err(lineno, "unexpected indentation")
                    parent = stack[-1]
                    if parent[2] == "seq":
                        new = parent[1] + 2
                    elif kind == "seq":
                        new = parent[1] + (0 if flush_seq else indent)
                    else:
                        new = parent[1] + indent
                stack.append([o, new, kind])
            break
        have_root = True

        # extra dashes on the same line, then the content after them
        last_new = new
        for d in dashes[1:]:
            last_new += 2
            stack.append([d, last_new, "seq"])
        rest_orig = pos if dashes else o
        rest_new = last_new + 2 if dashes else new

        value = None
        mapping = False
        if rest and not rest.startswith("#"):
            value = split_mapping(rest)
            mapping = value is not None
            if not mapping:
                value = rest
            if mapping and dashes:
                stack.append([rest_orig, rest_new, "map"])
        elif dashes:
            value = ""

        if dashes:
            text_out = " ".join("-" * len(dashes)) + (" " + rest if rest else "")
        else:
            text_out = rest

        emit_buffer(new, o)
        out.append(" " * new + text_out)

        # what does this line leave open for the next one?
        prev_empty_key = None
        expect_child = False
        region = None
        v = (value or "").strip()
        if _EMPTY_VALUE.match(v):
            expect_child = True
            if mapping:
                prev_empty_key = rest_orig
        else:
            if mapping:
                owner_orig, owner_new = rest_orig, rest_new
            elif dashes:
                owner_orig, owner_new = dashes[-1], last_new
            else:
                owner_orig, owner_new = o, new
            core = _PROPS.sub("", v)
            if _BLOCK_HEADER.match(core):
                header = core.split("#")[0]
                # an explicit indent digit (|2) ties the content to its parent: keep the offset
                fixed = re.search(r"[1-9]", header) is not None
                region = {"kind": "block", "owner": owner_orig,
                          "delta": owner_new - owner_orig if fixed else None,
                          "target": owner_new + (indent if mapping or not dashes else 2),
                          "keep": "+" in header}
                region_blanks = []
            else:
                st = _initial_state(core)
                if _is_open(st):
                    flow = {"state": st, "delta": owner_new - owner_orig,
                            "min": owner_new + (0 if core[0] in "[{" else 1)}
                elif core[0] not in "\"'[{":
                    region = {"kind": "plain", "owner": owner_orig,
                              "delta": owner_new - owner_orig, "keep": False}
                    region_blanks = []

    if flow is not None:
        raise FormatError("unterminated quote or bracket at end of file")

    emit_buffer(None, None)
    result = "\n".join(out).rstrip("\n")
    return ("\ufeff" if bom else "") + result + "\n"


# ── safety checks ────────────────────────────────────────────────────────────

def _signature(text):
    """Every non-blank line with indentation and dash spacing normalised away."""
    sig = []
    for line in text.split("\n"):
        s = line.strip()
        if not s:
            continue
        dashes = ""
        while s.startswith("-") and (len(s) == 1 or s[1] in " \t"):
            dashes += "-"
            s = s[1:].lstrip()
        sig.append(dashes + "|" + s)
    return sig


def _semantic_check(before, after):
    """True/False if PyYAML is available and can compare the two, else None."""
    try:
        import yaml
    except ImportError:
        return None

    class Loader(yaml.SafeLoader):
        pass

    def unknown_tag(loader, suffix, node):
        if isinstance(node, yaml.ScalarNode):
            value = loader.construct_scalar(node)
        elif isinstance(node, yaml.SequenceNode):
            value = loader.construct_sequence(node, deep=True)
        else:
            value = loader.construct_mapping(node, deep=True)
        return ("!" + suffix, value)

    Loader.add_multi_constructor("!", unknown_tag)
    try:
        original = list(yaml.load_all(before, Loader=Loader))
    except Exception:
        return None
    try:
        formatted = list(yaml.load_all(after, Loader=Loader))
    except Exception:
        return False
    return original == formatted


def safe_format(text, indent=2, flush_seq=False):
    """format_text plus checks: whitespace-only change, stable, same data."""
    once = format_text(text, indent, flush_seq)
    if _signature(once) != _signature(text.replace("\r\n", "\n").replace("\r", "\n")):
        raise FormatError("internal check failed: more than whitespace changed")
    if format_text(once, indent, flush_seq) != once:
        raise FormatError("internal check failed: formatting is not stable")
    if _semantic_check(text, once) is False:
        raise FormatError("internal check failed: parsed data differs after formatting")
    return once


# ── files ────────────────────────────────────────────────────────────────────

def iter_files(paths):
    for raw in paths:
        if os.path.isdir(raw):
            for root, dirs, files in os.walk(raw):
                dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
                for name in sorted(files):
                    if name.lower().endswith(EXTENSIONS):
                        yield os.path.join(root, name)
        else:
            yield raw  # a file (or a bad path, reported by the caller)


def write_atomic(path, content):
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".yaml.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def unified_diff(path, before, after):
    return "".join(difflib.unified_diff(
        before.splitlines(keepends=True),
        after.splitlines(keepends=True),
        fromfile=f"a/{path}", tofile=f"b/{path}",
    ))


# ── cli ──────────────────────────────────────────────────────────────────────

def show_usage():
    box_line("   Usage: yaml [options] file-or-dir ...")
    box_line()
    box_line("   --check, -c    don't write, exit 1 if anything needs formatting")
    box_line("   --diff, -d     don't write, print what would change")
    box_line("   --indent, -i N mapping indent width (default 2)")
    box_line("   --flush-seq    keep list dashes flush with their key")
    box_line("   --quiet, -q    only show files that changed or failed")
    box_line("   -              read stdin, write formatted YAML to stdout")


def main():
    args = sys.argv[1:]

    if "--help" in args:
        box_top()
        box_line("yaml — re-indent and tidy YAML files")
        box_line()
        show_usage()
        box_bottom()
        return

    check = diff = quiet = flush_seq = False
    indent = 2
    paths = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("--check", "-c"):
            check = True
        elif arg in ("--diff", "-d"):
            diff = True
        elif arg in ("--quiet", "-q"):
            quiet = True
        elif arg == "--flush-seq":
            flush_seq = True
        elif arg in ("--indent", "-i"):
            i += 1
            if i >= len(args) or not args[i].isdigit() or int(args[i]) < 1:
                box_top()
                box_line("❌ --indent needs a positive number.")
                box_bottom()
                sys.exit(2)
            indent = int(args[i])
        elif arg == "-" or not arg.startswith("-"):
            paths.append(arg)
        else:
            box_top()
            box_line(f"❌ Unknown option: {arg}")
            box_bottom()
            sys.exit(2)
        i += 1

    if paths == ["-"]:
        try:
            sys.stdout.write(safe_format(sys.stdin.read(), indent, flush_seq))
        except FormatError as e:
            print(f"yaml: {e}", file=sys.stderr)
            sys.exit(2)
        return

    if not paths:
        box_top()
        box_line("❌ No files specified.")
        box_line()
        show_usage()
        box_bottom()
        sys.exit(1)

    dry_run = check or diff
    changed = unchanged = errors = 0
    diffs = []

    box_top()
    box_line(f"🧹 yaml{' (dry run)' if dry_run else ''}")
    box_line()

    for path in iter_files(paths):
        try:
            with open(path, encoding="utf-8", newline="") as fh:
                before = fh.read()
        except (OSError, UnicodeDecodeError) as e:
            box_line(f"❌  {path} — {str(e).splitlines()[0]}")
            errors += 1
            continue

        try:
            after = safe_format(before, indent, flush_seq)
        except FormatError as e:
            box_line(f"❌  {path} — {e}")
            errors += 1
            continue

        if after == before:
            unchanged += 1
            if not quiet:
                box_line(f"✅  {path}")
            continue

        changed += 1
        if diff:
            diffs.append(unified_diff(path, before, after))
        if dry_run:
            box_line(f"⚠️   {path} — needs formatting")
        else:
            try:
                write_atomic(path, after)
            except OSError as e:
                box_line(f"❌  {path} — {e}")
                errors += 1
                changed -= 1
                continue
            box_line(f"🧹  {path}")

    box_line()
    verb = "would change" if dry_run else "changed"
    box_line(f"{changed} {verb}, {unchanged} unchanged, {errors} errors")
    box_bottom()

    for d in diffs:
        sys.stdout.write(d)

    if errors:
        sys.exit(2)
    if check and changed:
        sys.exit(1)


if __name__ == "__main__":
    main()
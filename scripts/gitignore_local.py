#!/usr/bin/env python3
# gitignore_local.py — hide local changes: skip-worktree for tracked files, .git/info/exclude for the rest

import fnmatch
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
from boxprint import box_top, box_bottom, box_line

GLOB_CHARS = set("*?[")
STATE_NAMES = {"h": "assume-unchanged", "s": "assume-unchanged + skip-worktree", "M": "unmerged"}

def find_git_root():
    current = os.path.abspath(os.getcwd())
    while True:
        if os.path.isdir(os.path.join(current, ".git")):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent

def get_exclude_path(git_root):
    return os.path.join(git_root, ".git", "info", "exclude")

def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)

def box(*lines):
    box_top()
    for line in lines:
        box_line(line)
    box_bottom()

def fail(*lines):
    box(*lines)
    sys.exit(1)

def read_entries(exclude_path):
    if not os.path.exists(exclude_path):
        return []
    with open(exclude_path) as f:
        lines = f.read().splitlines()
    return [l.strip() for l in lines if l.strip() and not l.startswith("#")]

def tracked_files(*paths, cwd=None):
    """Return [(tag, path)] for tracked files at or under paths, relative to cwd."""
    # literal so a pattern like '*.patch' isn't expanded against tracked files
    out = git("--literal-pathspecs", "ls-files", "-v", "-z", "--", *paths, cwd=cwd).stdout
    return [(item[0], item[2:]) for item in out.split("\0") if item]

def to_exclude_entry(git_root, path, is_dir):
    """Convert a cwd-relative path or pattern into an entry relative to the repo root, or None if outside it."""
    bare = path.rstrip("/")
    # a slash-free glob like '*.patch' matches at any depth, so keep it as typed
    if GLOB_CHARS & set(bare) and "/" not in bare:
        rel = bare
    else:
        rel = os.path.relpath(os.path.abspath(bare), git_root).replace(os.sep, "/")
        if rel == "." or rel.startswith("../"):
            return None
        # leading slash anchors the entry to the repo root instead of matching at any depth
        rel = "/" + rel
    return rel + "/" if is_dir else rel

def exclude_label(path, is_dir):
    if GLOB_CHARS & set(path):
        return "pattern"
    if not os.path.exists(path):
        return "nothing exists at this path"
    return "untracked directory" if is_dir else "untracked file"

def confirm(question):
    box_line(f"   {question} y/N")
    box_bottom()
    if not sys.stdin.isatty():
        box("⚠️  stdin is not a terminal, answering N.")
        return False
    try:
        return input("   > ").strip().lower() == "y"
    except (KeyboardInterrupt, EOFError):
        print()
        return False

def plan(git_root, exclude_path, paths, dir_mode):
    """Sort paths into skip-worktree toggles, exclude additions/removals, and skipped paths."""
    existing = read_entries(exclude_path)
    skipped, worktree, add, remove = [], {}, {}, []

    for path in paths:
        if path.startswith("-"):
            skipped.append(f"{path}: unknown option (-d must come first)")
            continue
        if os.path.isfile(path.rstrip("/")):
            path = path.rstrip("/")
        if os.path.abspath(path) in (os.getcwd(), git_root):
            skipped.append(f"{path}: pass an explicit path, not the current directory or repo root")
            continue

        files = tracked_files(path)
        is_dir = (path.endswith("/") or os.path.isdir(path)
                  or any(os.path.normpath(f) != os.path.normpath(path) for _, f in files))
        if is_dir and not dir_mode:
            skipped.append(f"{path}: is a directory, use: ignore -d {path}")
            continue
        if dir_mode and not is_dir and os.path.exists(path):
            skipped.append(f"{path}: not a directory, use: ignore {path}")
            continue

        if files:
            other = [(t, f) for t, f in files if t not in ("H", "S")]
            if other:
                states = ", ".join(f"{f} is {STATE_NAMES.get(t, t)}" for t, f in other)
                skipped.append(f"{path}: can't toggle skip-worktree, {states}")
                continue
            hide = not all(t == "S" for t, _ in files)
            worktree.update({f: hide for _, f in files})
            continue

        entry = to_exclude_entry(git_root, path, dir_mode)
        # also catch older entries for the same path written without the leading or trailing slash
        current = [e for e in existing if entry and e.strip("/") == entry.strip("/")]
        if entry is None:
            skipped.append(f"{path}: outside the repository")
        elif current:
            remove += [e for e in current if e not in remove]
        else:
            ignored = git("check-ignore", "-v", "--", path)
            if ignored.returncode == 0:
                source = ignored.stdout.strip().partition("\t")[0]
                skipped.append(f"{path}: already ignored by {source}")
            else:
                add.setdefault(entry, exclude_label(path, dir_mode))

    return skipped, worktree, add, remove

def toggle_skip_worktree(worktree):
    groups = [
        ("--skip-worktree", [f for f, h in worktree.items() if h], "🙈 Hidden from git (skip-worktree on):"),
        ("--no-skip-worktree", [f for f, h in worktree.items() if not h], "👀 Visible to git again (skip-worktree off):"),
    ]
    lines = []
    for flag, files, header in groups:
        if not files:
            continue
        if lines:
            lines.append("")
        result = git("update-index", flag, "--", *files)
        if result.returncode != 0:
            lines.append(f"❌ git update-index {flag} failed: {result.stderr.strip()}")
        else:
            lines += [header, "", *[f"   {f}" for f in files]]
    box(*lines)

def write_exclude(exclude_path, add, remove):
    lines = []
    if os.path.exists(exclude_path):
        with open(exclude_path) as f:
            lines = f.read().splitlines()
    # keep comments and blank lines, drop removed entries, append new ones
    lines = [l for l in lines if l.strip() not in remove] + list(add)
    os.makedirs(os.path.dirname(exclude_path), exist_ok=True)
    with open(exclude_path, "w") as f:
        f.write("\n".join(lines) + "\n")

def toggle_exclude(exclude_path, add, remove):
    if not add and not remove:
        return

    width = max(len(e) for e in add) if add else 0
    box_top()
    if add:
        box_line("📄 Not ignored yet:")
        box_line()
        for entry, label in add.items():
            box_line(f"   + {entry.ljust(width)}  ({label})")
    if remove:
        if add:
            box_line()
        box_line("📄 Already in .git/info/exclude:")
        box_line()
        for entry in remove:
            box_line(f"   - {entry}")
    box_line()

    if add and remove:
        question = "Add (+) and remove (-) these in .git/info/exclude?"
    else:
        question = "Add to .git/info/exclude?" if add else "Remove from .git/info/exclude?"
    if not confirm(question):
        return

    write_exclude(exclude_path, add, remove)
    lines = []
    if add:
        lines += ["✅ Added to .git/info/exclude:", "", *[f"   {e}" for e in add]]
    if remove:
        if lines:
            lines.append("")
        lines += ["🗑️  Removed from .git/info/exclude:", "", *[f"   {e}" for e in remove]]
    box(*lines)

def is_anchored_literal(entry):
    """True for entries like '/foo' or 'a/b/' that name exactly one path relative to the repo root."""
    special = GLOB_CHARS & set(entry) or "\\" in entry or entry.startswith("!")
    return not special and "/" in entry.rstrip("/")

def literal_matches(git_root, entry, tracked):
    rel = entry.strip("/")
    full = os.path.join(git_root, rel)
    if os.path.isdir(full):
        return [rel + "/"]
    # exclude has no effect on tracked files, and a trailing slash only matches directories
    if os.path.lexists(full) and not entry.endswith("/") and rel not in tracked:
        return [rel]
    return []

def pattern_owner(patterns, git_root, match):
    """Approximate which pattern hid match; git lets the last matching pattern win."""
    parts = match.rstrip("/").split("/")
    is_dir = match.endswith("/") or os.path.isdir(os.path.join(git_root, match))
    # a pattern matching any parent directory hides everything under it
    candidates = [("/".join(parts[:i]), i < len(parts) or is_dir) for i in range(1, len(parts) + 1)]
    for pattern in reversed(patterns):
        if pattern.startswith("!"):
            continue
        pat = pattern.rstrip("/")
        if pat.startswith("**/"):
            pat = pat[3:]
        for path, path_is_dir in candidates:
            if pattern.endswith("/") and not path_is_dir:
                continue
            if "/" in pat:
                hit = fnmatch.fnmatchcase(path, pat.lstrip("/"))
            else:
                hit = fnmatch.fnmatchcase(os.path.basename(path), pat)
            if hit:
                return pattern
    return None

def list_ignored(git_root, exclude_path):
    tracked = tracked_files(cwd=git_root)
    rows = [("skip-worktree", f) for t, f in tracked if t in ("S", "s")]
    tracked = {f for _, f in tracked}

    entries = read_entries(exclude_path)
    found = {e: literal_matches(git_root, e, tracked) for e in entries if is_anchored_literal(e)}
    patterns = [e for e in entries if e not in found]
    if patterns:
        # one walk of the untracked tree for all patterns, in file order so negations still apply
        excludes = [arg for p in patterns for arg in ("-x", p)]
        out = git("ls-files", "-o", "-i", "--directory", "-z", *excludes, cwd=git_root).stdout
        matches = sorted(filter(None, out.split("\0")))
        # git also lists parent directories whose contents are all ignored; keep only the deepest match
        matches = [m for m, nxt in zip(matches, matches[1:] + [""]) if not (m.endswith("/") and nxt.startswith(m))]
        for match in matches:
            found.setdefault(pattern_owner(patterns, git_root, match) or "?", []).append(match)

    for entry in entries + (["?"] if "?" in found else []):
        if entry.startswith("!"):
            rows.append((f"exclude: {entry}", "(re-includes matching paths)"))
        else:
            rows += [(f"exclude: {entry}", m) for m in found.get(entry, [])] or [(f"exclude: {entry}", "(no matching files)")]

    if not rows:
        box("No files hidden by skip-worktree or .git/info/exclude.")
        return
    width = max(len(where) for where, _ in rows)
    box("📋 Ignored locally:", "", *[f"   {where.ljust(width)}  {path}" for where, path in rows])

def print_usage():
    box("Usage:", "",
        "   ignore -l             list locally ignored files",
        "   ignore <file>...      tracked: toggle skip-worktree",
        "                         untracked: prompt to toggle .git/info/exclude",
        "   ignore -d <dir>...    same, for directories")

def main():
    git_root = find_git_root()
    if git_root is None:
        fail("❌ No .git directory found.")

    exclude_path = get_exclude_path(git_root)
    args = sys.argv[1:]

    if not args or args[0] in ("--help", "-h"):
        print_usage()
        return

    if args[0] == "-l":
        list_ignored(git_root, exclude_path)
        return

    dir_mode = args[0] == "-d"
    paths = args[1:] if dir_mode else args
    if not paths:
        fail("❌ Specify a directory. Usage: ignore -d <dir>...")

    skipped, worktree, add, remove = plan(git_root, exclude_path, paths, dir_mode)
    if skipped:
        box("⚠️  Skipped:", "", *[f"   {s}" for s in skipped])
    if worktree:
        toggle_skip_worktree(worktree)
    toggle_exclude(exclude_path, add, remove)
    if skipped:
        sys.exit(1)

if __name__ == "__main__":
    main()

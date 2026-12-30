#!/usr/bin/env python3
# git_add.py — fuzzy git add by filename pattern

import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from boxprint import box_top, box_bottom, box_line


def get_changed_files():
    """Return files with unstaged changes, including untracked files."""
    result = subprocess.run(
        ["git", "status", "--porcelain", "-uall"],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        return []
    files = []
    for line in result.stdout.splitlines():
        if len(line) < 4:
            continue
        # The second status column describes worktree changes, not staged changes.
        if line[1] == " ":
            continue
        filepath = line[3:].strip('"')
        if " -> " in filepath:
            filepath = filepath.split(" -> ")[-1].strip('"')
        files.append(filepath)
    return files


def find_matches(pattern, files):
    """Match basenames first, falling back to full paths if none match."""
    pattern_lower = pattern.lower()
    basename_matches = [
        f for f in files if pattern_lower in os.path.basename(f).lower()
    ]
    if basename_matches:
        return basename_matches
    return [f for f in files if pattern_lower in f.lower()]


def git_add(files):
    result = subprocess.run(["git", "add"] + files, capture_output=True, text=True)
    return result.returncode == 0, result.stderr.strip() or result.stdout.strip()


def main():
    args = sys.argv[1:]

    if args and args[0] in ("--help", "-h"):
        box_top()
        box_line("ga — fuzzy git add by filename pattern")
        box_line()
        box_line("   Usage: ga <pattern> [pattern2 ...]")
        box_line("          ga .                  add everything")
        box_line()
        box_line("   Matches unstaged/untracked files by basename first.")
        box_line("   If no basenames match, searches full paths for <pattern>.")
        box_line("   Flags and '.' are passed straight to 'git add'.")
        box_line()
        box_line("   ── git add --help ──")
        box_bottom()
        subprocess.run(["git", "add", "--help"])
        return

    if len(sys.argv) < 2:
        box_top()
        box_line("Usage: ga <pattern> [pattern2 ...]")
        box_line("       ga .         (add everything)")
        box_bottom()
        return

    # Pass through flags and path-like args directly to git add
    def is_passthrough(a):
        return (
            a.startswith("-")
            or a == "."
            or a == ".."
            or a.startswith("./")
            or a.startswith("../")
            or a.startswith("/")
        )

    if any(is_passthrough(a) for a in args):
        subprocess.run(["git", "add"] + args)
        return

    changed_files = get_changed_files()

    if not changed_files:
        box_top()
        box_line("No changed files to add.")
        box_bottom()
        return

    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True, text=True, check=True
    )
    repo_root = result.stdout.strip()
    to_add = []

    for pattern in args:
        # If it contains a slash, treat as a direct path
        if "/" in pattern:
            to_add.append(pattern)
            continue

        matches = find_matches(pattern, changed_files)

        if not matches:
            box_top()
            box_line(f"🔍 No changed files matching: {pattern}")
            box_bottom()
            continue

        # Status paths are root-relative, but git add uses the current directory.
        matches = [
            os.path.relpath(os.path.join(repo_root, path))
            for path in matches
        ]

        if len(matches) == 1:
            to_add.append(matches[0])
            continue

        # Multiple matches — prompt
        box_top()
        box_line(f"🔍 {len(matches)} matches for \"{pattern}\":")
        box_line()
        for f in matches:
            box_line(f"   {f}")
        box_line()
        box_line("   Add all? y/N")
        box_bottom()

        try:
            choice = input("   > ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print()
            continue

        if choice == "y":
            to_add.extend(matches)

    # Deduplicate while preserving order
    seen = set()
    unique = []
    for f in to_add:
        if f not in seen:
            seen.add(f)
            unique.append(f)
    to_add = unique

    if not to_add:
        return

    success, error = git_add(to_add)
    if success:
        box_top()
        box_line("✅ Added:")
        for f in to_add:
            box_line(f"   {f}")
        box_bottom()
    else:
        box_top()
        box_line("❌ git add failed")
        if error:
            box_line()
            for line in error.splitlines():
                box_line(line)
        box_bottom()
        sys.exit(1)


if __name__ == "__main__":
    main()

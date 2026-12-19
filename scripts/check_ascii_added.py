#!/usr/bin/env python3
"""Fail when a line added to a .js/.jsx file since <base> holds a non-ASCII byte.

CLAUDE.md's OXC rule: the frontend's JS and JSX must be ASCII, even in comments. Lines already in the files are left
alone (some older ones are not ASCII); only the lines a branch adds are checked.

Usage: python scripts/check_ascii_added.py [base]       (default origin/main; compares base...HEAD)
"""
import re
import subprocess
import sys

EXTS = ("*.js", "*.jsx", "*.mjs", "*.cjs")


def added_lines(diff):
    """(path, line number, text) of every added line in a unified diff with no context (-U0)."""
    path, ln = None, 0
    for raw in diff.splitlines():
        if raw.startswith(b"+++ "):
            path = raw[6:].decode("utf-8", "replace") if raw.startswith(b"+++ b/") else None
        elif raw.startswith(b"@@"):
            m = re.match(rb"@@ -\S+ \+(\d+)", raw)
            ln = int(m.group(1)) if m else 0
        elif raw.startswith(b"+") and path:
            yield path, ln, raw[1:]
            ln += 1


def violations(diff):
    return [(p, n, t) for p, n, t in added_lines(diff) if any(b > 127 for b in t)]


def main(argv):
    base = argv[1] if len(argv) > 1 else "origin/main"
    diff = subprocess.run(["git", "diff", "-U0", "--no-color", f"{base}...HEAD", "--", *EXTS],
                          check=True, capture_output=True).stdout
    bad = violations(diff)
    for p, n, t in bad:
        col = next(i for i, b in enumerate(t) if b > 127)
        print(f"{p}:{n}:{col + 1}: non-ASCII in an added line: {t.decode('utf-8', 'replace').strip()[:80]}")
    print("Clean" if not bad else f"{len(bad)} added line(s) with non-ASCII characters (use -- for dashes, (c), v)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

#!/usr/bin/env python3
"""The latest GitHub Actions result of every workflow on a branch (default main), checked independently of a push.

Prints one line per workflow (its newest completed run: conclusion, event, commit, age, link) and exits 1 when any
newest result is not a success, 2 when GitHub could not be asked. Uses the gh CLI (already signed in for the
publishing steps); no token is read here.

Usage: python scripts/ci_status.py [--branch main] [--max-age-hours 36] [--json]
  --max-age-hours: also fail when a test workflow's newest completed run on the branch is older than this
                   (the CI workflow runs daily, so an old result means the schedule stopped)
"""
import argparse
import datetime as dt
import json
import subprocess
import sys

TEST_WORKFLOWS = ("CI", "Crop engine tests")      # workflows whose staleness matters (deploys run only on change)


def runs(branch, limit=60):
    out = subprocess.run(["gh", "run", "list", "--branch", branch, "--limit", str(limit), "--json",
                          "workflowName,status,conclusion,event,headSha,createdAt,url"],
                         check=True, capture_output=True, text=True, timeout=60).stdout
    return json.loads(out)


def latest(rs):
    """The newest completed run of each workflow (gh lists newest first)."""
    out = {}
    for r in rs:
        if r["status"] == "completed" and r["workflowName"] not in out:
            out[r["workflowName"]] = r
    return out


def verdict(newest, now, max_age_h):
    problems = []
    for name, r in newest.items():
        if r["conclusion"] != "success":
            problems.append(f"{name}: {r['conclusion']}")
    for name in TEST_WORKFLOWS:
        r = newest.get(name)
        if r is None:
            problems.append(f"{name}: no completed run")
            continue
        age = (now - dt.datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00"))).total_seconds() / 3600
        if max_age_h and age > max_age_h:
            problems.append(f"{name}: newest result is {age:.0f} h old")
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--branch", default="main")
    ap.add_argument("--max-age-hours", type=float, default=36)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    try:
        newest = latest(runs(a.branch))
    except (subprocess.SubprocessError, OSError, json.JSONDecodeError) as e:
        print(f"could not ask GitHub: {e}")
        return 2
    now = dt.datetime.now(dt.timezone.utc)
    problems = verdict(newest, now, a.max_age_hours)
    if a.json:
        print(json.dumps({"branch": a.branch, "ok": not problems, "problems": problems, "latest": newest}, indent=1))
    else:
        for name, r in sorted(newest.items()):
            age = (now - dt.datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00"))).total_seconds() / 3600
            print(f"{name:28s} {r['conclusion']:10s} {r['event']:18s} {r['headSha'][:7]} {age:5.1f} h ago  {r['url']}")
        print("OK" if not problems else "NOT OK: " + "; ".join(problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

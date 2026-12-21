"""scripts/check_ascii_added.py and scripts/ci_status.py: the CI helpers (CLAUDE.md OXC rule; latest CI result on main)."""
import datetime as dt
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ascii_check = _load("check_ascii_added")
ci_status = _load("ci_status")

DIFF = """diff --git a/frontend/src/A.jsx b/frontend/src/A.jsx
--- a/frontend/src/A.jsx
+++ b/frontend/src/A.jsx
@@ -10,0 +11,2 @@ x
+const a = 1 // ok -- dash
+const b = 2 // bad — dash
@@ -40 +42 @@ y
-old — line
+new line
diff --git a/frontend/src/Gone.jsx b/frontend/src/Gone.jsx
--- a/frontend/src/Gone.jsx
+++ /dev/null
@@ -1 +0,0 @@
-gone ©
""".encode("utf-8")


def test_only_added_non_ascii_lines_are_reported():
    added = list(ascii_check.added_lines(DIFF))
    assert [(p, n) for p, n, _ in added] == [("frontend/src/A.jsx", 11), ("frontend/src/A.jsx", 12), ("frontend/src/A.jsx", 42)]
    bad = ascii_check.violations(DIFF)
    assert [(p, n) for p, n, _ in bad] == [("frontend/src/A.jsx", 12)]          # removed lines are not checked


def _run(name, conclusion, hours_ago, now):
    t = (now - dt.timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"workflowName": name, "status": "completed", "conclusion": conclusion, "event": "push",
            "headSha": "abc1234def", "createdAt": t, "url": "u"}


def test_ci_status_takes_the_newest_completed_run_of_each_workflow():
    now = dt.datetime(2026, 12, 5, 12, tzinfo=dt.timezone.utc)
    rs = [{"workflowName": "CI", "status": "in_progress", "conclusion": "", "createdAt": "2026-12-05T11:59:00Z"},
          _run("CI", "success", 2, now), _run("CI", "failure", 30, now),
          _run("Crop engine tests", "failure", 3, now), _run("Crop engine tests", "success", 20, now)]
    newest = ci_status.latest(rs)
    assert newest["CI"]["conclusion"] == "success" and newest["Crop engine tests"]["conclusion"] == "failure"
    assert ci_status.verdict(newest, now, 36) == ["Crop engine tests: failure"]


def test_ci_status_flags_a_stale_or_missing_test_workflow():
    now = dt.datetime(2026, 12, 5, 12, tzinfo=dt.timezone.utc)
    newest = ci_status.latest([_run("CI", "success", 50, now), _run("Deploy GitHub Pages", "success", 200, now)])
    assert ci_status.verdict(newest, now, 36) == ["CI: newest result is 50 h old", "Crop engine tests: no completed run"]
    assert ci_status.verdict(newest, now, 0) == ["Crop engine tests: no completed run"]

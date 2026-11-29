"""crop_engine.run_all's wall-clock time limit (run_until): a child past the deadline is stopped with what it started."""
import os
import subprocess
import sys
import time

import pytest

from crop_engine import proc, run_all


def test_child_ending_before_the_deadline_gives_its_exit_code(monkeypatch):
    monkeypatch.setattr(proc, "POLL", 0.2)
    assert run_until_code([sys.executable, "-c", "import sys; sys.exit(3)"], time.time() + 30) == 3
    assert run_until_code([sys.executable, "-c", "pass"], None) == 0


def test_child_past_the_wall_clock_deadline_is_stopped(monkeypatch, tmp_path):
    monkeypatch.setattr(proc, "POLL", 0.2)
    flag = (tmp_path / "still_running").as_posix()
    # the child starts a grandchild that would write the flag after 4 s: stopping the child must stop it too
    code = ("import subprocess, sys, time; "
            f"subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(4); open(\"{flag}\", \"w\").write(\"x\")']); "
            "time.sleep(30)")
    t0 = time.time()
    assert run_until_code([sys.executable, "-c", code], time.time() + 1) is None
    assert time.time() - t0 < 10
    time.sleep(5)
    assert not os.path.exists(flag)


def test_a_deadline_already_past_stops_the_child_at_the_first_check(monkeypatch):
    """After a sleep or standby the deadline may be long past: the child is stopped at once."""
    monkeypatch.setattr(proc, "POLL", 0.2)
    t0 = time.time()
    assert run_until_code([sys.executable, "-c", "import time; time.sleep(30)"], time.time() - 3600) is None
    assert time.time() - t0 < 5


def run_until_code(cmd, end):
    return run_all.run_until(cmd, None, end)


def orphan_child(tmp_path, then):
    """A child that starts a middle process, which starts a grandchild and exits at once: the grandchild's parent is
    gone, as with the pool workers left by the scenarios on 26-27 Nov 2026 (taskkill /T, which follows parent links,
    missed them). The grandchild writes `flag` after 4 s if it is still running. Then the child runs `then`."""
    flag = tmp_path / "orphan_ran"
    grand = tmp_path / "grandchild.py"
    grand.write_text("\n".join(["import time", "time.sleep(4)", f"open({str(flag)!r}, 'w').write('x')", ""]))
    middle = tmp_path / "middle.py"
    middle.write_text("\n".join(["import subprocess, sys", f"subprocess.Popen([sys.executable, {str(grand)!r}])", ""]))
    child = tmp_path / "child.py"
    child.write_text("\n".join(["import subprocess, sys, time", f"subprocess.run([sys.executable, {str(middle)!r}])",
                                then, ""]))
    return [sys.executable, str(child)], flag


@pytest.mark.skipif(os.name != "nt", reason="the kill-on-close job is Windows only")
def test_a_grandchild_whose_parent_exited_is_stopped_at_the_deadline(monkeypatch, tmp_path):
    monkeypatch.setattr(proc, "POLL", 0.2)
    cmd, flag = orphan_child(tmp_path, "time.sleep(30)")
    assert run_until_code(cmd, time.time() + 2) is None
    time.sleep(5)
    assert not flag.exists()


@pytest.mark.skipif(os.name != "nt", reason="the kill-on-close job is Windows only")
def test_nothing_is_left_running_when_the_child_ends_on_its_own(monkeypatch, tmp_path):
    monkeypatch.setattr(proc, "POLL", 0.2)
    cmd, flag = orphan_child(tmp_path, "time.sleep(1)")
    assert run_until_code(cmd, time.time() + 30) == 0
    time.sleep(5)
    assert not flag.exists()


@pytest.mark.skipif(os.name != "nt", reason="the kill-on-close job is Windows only")
def test_a_left_behind_process_no_longer_holds_the_log_open(monkeypatch, tmp_path):
    """The child's stdout is a log file; a grandchild inherits it. After the run the log can be renamed (Windows
    refuses while any process holds it open), so the next day's run can append to it."""
    monkeypatch.setattr(proc, "POLL", 0.2)
    log = tmp_path / "update.log"
    code = ("import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
            "print('child done', flush=True)")
    with open(log, "w") as f:
        assert proc.run_until([sys.executable, "-c", code], time.time() + 30, stdout=f, stderr=subprocess.STDOUT) == 0
    time.sleep(1)
    log.rename(tmp_path / "renamed.log")
    assert "child done" in (tmp_path / "renamed.log").read_text()

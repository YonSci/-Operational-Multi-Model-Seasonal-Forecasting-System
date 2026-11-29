"""crop_engine.run_all's wall-clock time limits (run_until): a child past the deadline is stopped with what it started,
and the regional outlook and its temperature top-up keep to their own limits."""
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


def fake_run_until(monkeypatch, codes):
    """run_all.run_until recording (module run, deadline) and answering from `codes` (module -> exit code or None)."""
    calls = []

    def run(cmd, env, end):
        mod = cmd[cmd.index("-m") + 1]
        calls.append((mod, cmd, end))
        return codes.get(mod, 0)
    monkeypatch.setattr(run_all, "run_until", run)
    return calls


def args(no_refresh=False):
    import argparse
    return argparse.Namespace(workers=1, no_refresh=no_refresh)


def test_the_regional_outlook_tops_up_its_temperature_on_its_own_then_runs_without_it(monkeypatch):
    """The top-up (Earth Engine) is its own child with its own short limit; the grid then runs with --no-refresh."""
    calls = fake_run_until(monkeypatch, {})
    t0 = time.time()
    end = t0 + 4 * 3600
    run_all.regional_outlook(args(), None, end)
    assert [c[0] for c in calls] == ["crop_engine.data.grid_temperature", "crop_engine.grid"]
    assert calls[0][2] <= time.time() + run_all.TOPUP_MINUTES * 60
    assert "--no-refresh" in calls[1][1]
    assert calls[1][2] <= time.time() + run_all.GRID_MINUTES * 60 < end


def test_a_topup_that_does_not_finish_leaves_the_grid_on_the_files_on_disk(monkeypatch, capsys):
    """28 Nov 2026: an Earth Engine request never returned and the grid waited in it for 3 h 20 min."""
    calls = fake_run_until(monkeypatch, {"crop_engine.data.grid_temperature": None})
    run_all.regional_outlook(args(), None, time.time() + 4 * 3600)
    assert [c[0] for c in calls] == ["crop_engine.data.grid_temperature", "crop_engine.grid"]
    assert "top-up stopped" in capsys.readouterr().out


def test_no_topup_with_no_refresh_and_the_crop_steps_limit_still_applies(monkeypatch):
    calls = fake_run_until(monkeypatch, {})
    end = time.time() + 60
    run_all.regional_outlook(args(no_refresh=True), None, end)
    assert [c[0] for c in calls] == ["crop_engine.grid"]
    assert calls[0][2] == end                                  # the crop step's limit is the earlier one


def test_a_grid_stopped_at_its_own_limit_says_so(monkeypatch, capsys):
    fake_run_until(monkeypatch, {"crop_engine.grid": None})
    run_all.regional_outlook(args(), None, time.time() + 4 * 3600)
    assert f"its own limit of {run_all.GRID_MINUTES} min" in capsys.readouterr().out


def test_a_hung_topup_child_is_really_stopped_at_its_limit(monkeypatch, tmp_path):
    """End to end with the real run_until: a top-up that hangs is stopped after TOPUP_MINUTES and the grid starts."""
    monkeypatch.setattr(proc, "POLL", 0.2)
    monkeypatch.setattr(run_all, "TOPUP_MINUTES", 2 / 60)
    started = []
    real = run_all.run_until

    def run(cmd, env, end):
        mod = cmd[cmd.index("-m") + 1]
        started.append((mod, time.time()))
        if mod == "crop_engine.data.grid_temperature":           # stands in for a request that never returns
            return real([sys.executable, "-c", "import time; time.sleep(60)"], env, end)
        return 0
    monkeypatch.setattr(run_all, "run_until", run)
    t0 = time.time()
    run_all.regional_outlook(args(), None, t0 + 3600)
    assert [m for m, _ in started] == ["crop_engine.data.grid_temperature", "crop_engine.grid"]
    assert started[1][1] - t0 < 10

"""crop_engine.run_all: the gridded regional outlook runs right after the seasonal source, before the weather-model
runs, and not when the seasonal source failed; the management scenarios and nitrogen levels run in the time left at
the end, except those the tab has none of, which are rebuilt right after the regional outlook instead.
python -m pytest crop_engine/tests"""
import json
import subprocess
import sys
import types

from crop_engine import run_all


def _run(monkeypatch, sources, fail=(), missing=()):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        if "--list-sources" in cmd:
            return types.SimpleNamespace(returncode=0, stdout=json.dumps(sources) + "\n", stderr="")
        src = cmd[cmd.index("--sources") + 1] if "--sources" in cmd else None
        return types.SimpleNamespace(returncode=1 if src in fail else 0, stdout="", stderr="")

    def fake_until(cmd, env, end):
        return fake_run(cmd).returncode

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(run_all, "run_until", fake_until)
    monkeypatch.setattr(run_all.dashboard, "write_index", lambda: None)
    monkeypatch.setattr(run_all.dashboard, "write", lambda: None)
    for name in ("current_scenarios", "current_nitrogen"):          # missing: the tab would have none of them
        monkeypatch.setattr(run_all.dashboard, name, lambda name=name: None if name in missing else ("seasonal_x", {}))
    monkeypatch.setattr(sys, "argv", ["run_all", "--minutes", "240"])
    run_all.main()
    steps = []
    for c in calls[1:]:
        steps.append(c[c.index("--sources") + 1] if "--sources" in c else c[c.index("-m") + 1])
    return steps


def test_grid_runs_right_after_the_seasonal_source(monkeypatch):
    steps = _run(monkeypatch, ["seasonal", "mr-gfs_global", "s2s-ecmwf"])
    # its temperature top-up first, as its own child (its own time limit; run_all.regional_outlook)
    assert steps[:4] == ["seasonal", "crop_engine.data.grid_temperature", "crop_engine.grid", "mr-gfs_global"]
    assert steps.count("crop_engine.grid") == 1


def test_no_grid_when_the_seasonal_source_failed(monkeypatch):
    steps = _run(monkeypatch, ["seasonal", "mr-gfs_global"], fail=("seasonal",))
    assert "crop_engine.grid" not in steps
    assert "crop_engine.data.grid_temperature" not in steps


WEEKLY_END = ["crop_engine.run_nitrogen", "crop_engine.run_scenarios"]


def test_scenarios_and_nitrogen_run_at_the_end_when_the_tab_has_them(monkeypatch):
    steps = _run(monkeypatch, ["seasonal", "mr-gfs_global", "s2s-ecmwf"])
    assert steps == ["seasonal", "crop_engine.data.grid_temperature", "crop_engine.grid", "mr-gfs_global",
                     "s2s-ecmwf"] + WEEKLY_END


def test_scenarios_the_tab_has_none_of_are_rebuilt_before_the_weather_model_runs(monkeypatch):
    """17 Dec 2026: a change of the crop configuration voided them, and at the end the ~2 h rebuild did not fit."""
    steps = _run(monkeypatch, ["seasonal", "mr-gfs_global", "s2s-ecmwf"], missing=("current_scenarios",))
    assert steps[:4] == ["seasonal", "crop_engine.data.grid_temperature", "crop_engine.grid",
                         "crop_engine.run_scenarios"]
    assert steps.count("crop_engine.run_scenarios") == 1           # not again at the end
    assert steps[-1] == "crop_engine.run_nitrogen"                 # the weekly refresh of the one the tab has


def test_both_missing_rebuilt_nitrogen_first(monkeypatch):
    steps = _run(monkeypatch, ["seasonal", "mr-gfs_global"], missing=("current_scenarios", "current_nitrogen"))
    assert steps == ["seasonal", "crop_engine.data.grid_temperature", "crop_engine.grid"] + WEEKLY_END + \
        ["mr-gfs_global"]


def test_no_scenarios_or_nitrogen_when_the_seasonal_source_failed(monkeypatch):
    steps = _run(monkeypatch, ["seasonal", "mr-gfs_global"], fail=("seasonal",),
                 missing=("current_scenarios", "current_nitrogen"))
    assert steps == ["seasonal", "mr-gfs_global"]


def test_catch_up_keeps_to_its_own_limit(monkeypatch):
    """The rebuild before the weather-model runs gets at most SCENARIO_MINUTES, not the whole step's time."""
    import time
    seen = []
    monkeypatch.setattr(run_all, "run_until", lambda cmd, env, end: seen.append(end) or 0)
    monkeypatch.setattr(run_all.dashboard, "current_nitrogen", lambda: ("seasonal_x", {}))
    monkeypatch.setattr(run_all.dashboard, "current_scenarios", lambda: None)
    a = types.SimpleNamespace(workers=1)
    t0 = time.time()
    assert run_all.catch_up(a, {}, t0 + 10 * 3600) == {"crop_engine.run_scenarios"}
    assert len(seen) == 1 and seen[0] <= time.time() + run_all.SCENARIO_MINUTES * 60
    assert run_all.catch_up(a, {}, t0 - 1) == set()                # past the step's limit: nothing started

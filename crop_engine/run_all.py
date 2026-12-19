#!/usr/bin/env python3
"""
Crop outlook for every source, each in its own process (crop_engine.run_outlook --sources <one>): the memory of a run
is released before the next, and this parent imports nothing heavy. The first child also builds the benchmark and
tops up the ERA5-Land temperatures. The gridded regional outlook of the seasonal run (crop_engine/grid.py) runs right
after the seasonal source, before the weather-model runs: they can take the whole time limit, and with the grid last
it was not run at all (13-18 Nov 2026). It has its own limits (GRID_MINUTES, and TOPUP_MINUTES for its temperature
top-up), so it cannot take their time either (28 Nov 2026). Then, in the time left, the management scenarios (weekly)
and DSSAT's nitrogen levels (weekly, crop_engine/run_nitrogen.py), and the results index and the Crop outlook tab's
data are rewritten. When the tab would show no scenarios or no nitrogen levels at all (a change of the crop
configuration voids them), they are rebuilt first instead, right after the regional outlook (catch_up).

Used by the daily update (scripts/update_forecast.py):
  python -m crop_engine.run_all --workers 1 --minutes 240
  python -m crop_engine.run_all --sources seasonal s2s-ecmwf --force
"""
import argparse
import json
import os
import subprocess
import sys
import time

from crop_engine import config as C
from crop_engine import dashboard
from crop_engine import proc


def run_until(cmd, env, end):
    """Run a child until it ends or the wall clock passes `end` (time.time(); None: no limit). Returns its exit code,
    or None when it was stopped. Nothing it started is left running either way (crop_engine/proc.py: a kill-on-close
    job on Windows; on 26-27 Nov 2026 two scenario workers left behind held the update log open for two days)."""
    return proc.run_until(cmd, end, cwd=C.BASE, env=env)


TOPUP_MINUTES = 10   # the regional outlook's temperature top-up (Earth Engine; ~30 s): at most this, then files on disk
GRID_MINUTES = 150   # the regional outlook (35-100 min): at most this, so the weather-model runs after it keep time
SCENARIO_MINUTES = 165  # management scenarios rebuilt before the weather-model runs (catch_up): 2 workers took
                        # 126 min for 1632 runs on 14 Dec 2026, so ~145 min for the 1872 of 17 Dec
NITROGEN_MINUTES = 30   # DSSAT's nitrogen levels rebuilt before the weather-model runs (catch_up; 2 workers: 10 min)


def soonest(end, minutes):
    """The earlier of `end` (None: no limit) and `minutes` from now."""
    own = time.time() + minutes * 60
    return own if end is None else min(end, own)


def regional_outlook(a, env, end):
    """The gridded regional outlook of the seasonal run (crop_engine/grid.py: it writes its own tab data, grid.json;
    its benchmark is rebuilt only when its configuration changes), within the time left and at most GRID_MINUTES.

    Its ERA5-Land temperature top-up (crop_engine/data/grid_temperature.py, from Earth Engine) runs first, on its own
    and for at most TOPUP_MINUTES; the grid then runs with --no-refresh, on the files on disk if the top-up did not
    finish. On 28 Nov 2026 an Earth Engine request never returned (the project in restricted mode, the network
    dropping) and the grid waited in it, logging nothing, until the crop step's time limit 3 h 20 min later: none of
    the weather-model runs after it was run."""
    if end is not None and time.time() >= end:
        print("crop: time limit reached; regional outlook not run, the previous one kept", flush=True)
        return
    if not a.no_refresh:
        rc = run_until([sys.executable, "-m", "crop_engine.data.grid_temperature"], env, soonest(end, TOPUP_MINUTES))
        if rc is None:
            print(f"crop: regional outlook's temperature top-up stopped (limit {TOPUP_MINUTES} min); the files on disk "
                  "are used", flush=True)
        elif rc:
            print("crop: regional outlook's temperature top-up failed; the files on disk are used", flush=True)
        if end is not None and time.time() >= end:
            print("crop: time limit reached; regional outlook not run, the previous one kept", flush=True)
            return
    cmd = [sys.executable, "-m", "crop_engine.grid", "--workers", str(max(a.workers, 2)), "--no-refresh"]
    rc = run_until(cmd, env, soonest(end, GRID_MINUTES))
    if rc is None:
        why = "the time limit" if end is not None and time.time() >= end else f"its own limit of {GRID_MINUTES} min"
        print(f"crop: regional outlook stopped at {why}; the previous one kept", flush=True)
    elif rc:
        print("crop: regional outlook failed; the previous one kept", flush=True)


# the short one first, so a long scenario rebuild that runs out of time cannot keep it from the tab too
WEEKLY = [("nitrogen levels", "crop_engine.run_nitrogen", "current_nitrogen", NITROGEN_MINUTES),
          ("management scenarios", "crop_engine.run_scenarios", "current_scenarios", SCENARIO_MINUTES)]


def weekly_cmd(a, module):
    return [sys.executable, "-m", module, "--max-age-days", "7", "--workers", str(max(a.workers, 2)), "--no-dashboard"]


def catch_up(a, env, end):
    """DSSAT's nitrogen levels and the management scenarios of the seasonal run that the tab would not show at all
    (made with another crop configuration, or never: dashboard.current_scenarios / current_nitrogen), rebuilt right
    after the regional outlook, before the weather-model runs, each within its own limit. At the end of the step they
    got only the time the weather-model runs left: on 17 Dec 2026, after a change of the crop configuration (#96) had
    voided them, the ~2 h rebuild was stopped after 54 min and the tab lost both, with every night alike. The
    weather-model runs that do not fit after it keep their previous results for that night. Returns the modules run."""
    done = set()
    for what, module, current, minutes in WEEKLY:
        if getattr(dashboard, current)():
            continue
        if end is not None and time.time() >= end:
            print(f"crop: time limit reached; {what} not rebuilt", flush=True)
            break
        print(f"crop: no current {what} for the tab; rebuilt before the weather-model runs", flush=True)
        done.add(module)
        rc = run_until(weekly_cmd(a, module), env, soonest(end, minutes))
        if rc is None:
            why = "the time limit" if end is not None and time.time() >= end else f"its own limit of {minutes} min"
            print(f"crop: {what} stopped at {why}; the tab has none until they are rebuilt", flush=True)
        elif rc:
            print(f"crop: {what} failed; the tab has none until they are rebuilt", flush=True)
    return done


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sources", nargs="+", help="only these sources (default: seasonal and every run on disk)")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--climatology", action="store_true", help="rebuild the observed-weather benchmark")
    ap.add_argument("--force", action="store_true", help="rebuild runs already made from the same observations")
    ap.add_argument("--no-refresh", action="store_true", help="do not top up the ERA5-Land temperature series")
    ap.add_argument("--minutes", type=float, default=None,
                    help="time limit: the running source is stopped and no new one started after it (results so far kept)")
    a = ap.parse_args()
    end = time.time() + a.minutes * 60 if a.minutes else None     # wall clock (run_until)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    child = [sys.executable, "-m", "crop_engine.run_outlook"]
    # one BLAS thread: the engine's array work is element-wise, and each BLAS thread reserves ~60 MB at import
    # (821 MB → 113 MB per child on a 12-thread PC)
    env = {**os.environ, **{k: os.environ.get(k, "1") for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS")}}
    got = subprocess.run(child + ["--list-sources"], cwd=C.BASE, env=env, capture_output=True, text=True)
    if got.returncode:
        print(got.stderr[-2000:], file=sys.stderr)
        return 1
    sources = [s for s in json.loads(got.stdout.strip().splitlines()[-1]) if not a.sources or s in a.sources]
    failed = []
    caught_up = set()
    for k, s in enumerate(sources):
        if end is not None and time.time() >= end:
            failed += sources[k:]
            print(f"crop: time limit reached; not run: {', '.join(sources[k:])}", flush=True)
            break
        cmd = child + ["--sources", s, "--workers", str(a.workers), "--no-dashboard"] + (["--force"] if a.force else []) + \
              (["--climatology"] if a.climatology and k == 0 else []) + (["--no-refresh"] if k or a.no_refresh else [])
        rc = run_until(cmd, env, end)
        if rc is None:                                                   # the child is stopped; its previous results stay
            failed.append(s)
            print(f"crop: {s} stopped at the time limit", flush=True)
        elif rc:
            failed.append(s)
        if s == "seasonal" and "seasonal" not in failed:
            regional_outlook(a, env, end)
            caught_up = catch_up(a, env, end)
    # the management scenarios and DSSAT's nitrogen levels of the seasonal run in the time left (weekly; skipped when
    # catch_up has just rebuilt them, or tried; run_nitrogen is skipped without DSSAT)
    for what, module, _, _ in WEEKLY:
        if "seasonal" not in sources or "seasonal" in failed or module in caught_up:
            continue
        if end is not None and time.time() >= end:
            break
        rc = run_until(weekly_cmd(a, module), env, end)
        if rc is None:
            print(f"crop: {what} stopped at the time limit; the previous ones kept", flush=True)
        elif rc:
            print(f"crop: {what} failed; the previous ones kept", flush=True)
    dashboard.write_index()
    dashboard.write()
    if failed:
        print(f"crop: failed: {', '.join(failed)}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
update_forecast.py
──────────────────
Refresh the Kenya Short Rains forecast as new observations and medium-range forecasts arrive.

  1. Sync CHIRPS (scripts/regions.py, CHIRPS_VERSION): v3 (default), this year's CHIRPS v3 daily file
     (fao_download_chirps_v3.py: Earth Engine, then the CHC server); v2, re-download the final 2026 p25 file if CHC
     updated it and fetch any new preliminary
     daily p05 GeoTIFFs after the final record ends; rebuild the 0.25° preliminary NetCDF
  2. Seasonal (ECMWF SEAS5, latest init) re-run with observed CHIRPS spliced in up to the latest day
     → outputs/ecmwf_<mon>_obs_latest/ (+ run_meta.json); skipped when the observation date is unchanged
  3. Agronomic (planting) onset: CHIRPS + members, terciles, calibration, skill; Agri onset/cessation rules 1–3
     (after ICPAC); FAO water balance (CHIRPS v3 + ERA5-Land, when new CHIRPS v3 days arrive); the seasonal runs,
     rules and FAO definitions repacked for the hosted API
  4. Latest ECMWF ENS (open data) → 1–15 day outlook and composite planting-onset dates
  5. Satellite rainfall, multi-model 10–16 day forecasts; forecast runs joining each weather model (ECMWF ENS +
     extended range, NOAA GEFS 35-day, the medium-range models) to the latest-obs SEAS5 members, every method
     (forecast_runs.py); AI-model point rainfall forecasts for Ethiopia (AI_RAIN_DIR, not published); site reports,
     tracker data and page
  6. Hot-reload the local backend if it is running; record the completed update in backend/data_status.json
  7. With --publish: push the refreshed data to origin/main (publish_daily.py), which redeploys the live platform
  8. Experimental crop outlook (crop_engine.run_all, CROP_ENGINE.md), then a second publish with its tab data

When this PC's network drops (4 Dec 2026: no name lookups from about 20:20 to after 21:30, so every download, the
Earth Engine steps, the seasonal crop run and both publishes failed), the steps that failed while it was down are
run again once it is back: the downloads of step 4-5 (waiting up to NET_WAIT_DOWNLOADS min), the crop outlook's
failed runs (NET_WAIT_CROP min) and each publish (tried again for PUBLISH_MINUTES / PUBLISH_FINAL_MINUTES).

Usage:
  python scripts/update_forecast.py                 # everything, skip steps that are already current
  python scripts/update_forecast.py --force         # re-run seasonal + agro even if obs date unchanged
  python scripts/update_forecast.py --no-ens        # skip the ENS download
  python scripts/update_forecast.py --publish       # also publish the new data to the live platform
"""
import argparse
import datetime as dt
import email.utils
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd
import requests
import xarray as xr

BASE_DIR = Path(__file__).resolve().parent.parent
PY = sys.executable
sys.path.insert(0, str(BASE_DIR / "scripts"))
sys.path.append(str(BASE_DIR))             # crop_engine.proc (run_limited); last, so it shadows nothing
import regions  # noqa: E402

REGION = regions.get("kenya")
CHC = "https://data.chc.ucsb.edu/products/CHIRPS/v2.0"         # moved from products/CHIRPS-2.0 (404 since Oct 2026)
FINAL = BASE_DIR / "data" / "chirps_2026" / "chirps-v2.0.2026.days_p25.nc"
PRELIM_DIR = BASE_DIR / "data" / "chirps_prelim_2026"
PRELIM_NC = PRELIM_DIR / "chirps_prelim_2026_p25_kenya.nc"
YEAR = 2026
INIT_MONTH = 10                                    # latest SEAS5 initialization processed for this season
ECMWF_DIR = BASE_DIR / "data" / "seasonal_pr_downloads_ke" / f"ecmwf_{dt.date(2000, INIT_MONTH, 1):%b}".lower()
OUT_DIR = BASE_DIR / "outputs" / f"ecmwf_{dt.date(2000, INIT_MONTH, 1):%b}_obs_latest".lower()
WIN_START, WIN_END = 244, 365                      # Short Rains window (01 Sep – 31 Dec)
API = "http://127.0.0.1:8765"
# forecast runs: run dates of the last GAP_DAYS days the update missed are filled in (none before FIRST_RUN)
GAP_DAYS = 6
FIRST_RUN = dt.date(2026, 10, 25)
NWP_MODELS = ["ecmwf_ifs025", "ecmwf_ens_median", "gfs_global", "gem_global", "icon_global", "ukmo_global_deterministic_10km"]


def log(msg):
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


def run_limited(cmd, minutes, env, **kw):
    """Run a step for at most `minutes` of wall-clock time (checked against the clock, as Windows wait timers pause in
    sleep or Modern Standby). Returns the exit code, or None when stopped. Whether it ends or is stopped, nothing it
    started is left running: crop_engine/proc.py puts it in a kill-on-close job on Windows (the venv's python.exe is a
    launcher that starts a second python, and a step's pool workers left behind keep this log open, so the next day's
    run cannot write to it: 27-28 Nov 2026)."""
    from crop_engine import proc
    return proc.run_until(cmd, time.time() + minutes * 60, env=env, **kw)


# The network: hosts the update needs, looked up by name (on 4 Dec 2026 every failure was a failed name lookup). The
# network is taken as down when most of them fail, so one source's own outage does not hold the update up.
NET_HOSTS = ("github.com", "data.ecmwf.int", "archive-api.open-meteo.com", "oauth2.googleapis.com")
NET_WAIT_DOWNLOADS = 45     # min: waited for the network before the downloads that failed while it was down run again
NET_WAIT_CROP = 30          # min: waited before the crop outlook, and before its failed runs run again
PUBLISH_MINUTES = 10        # min: the first publish is tried again for this long (the crop publish carries it too)
PUBLISH_FINAL_MINUTES = 90  # min: the last publish of the day is tried again for this long


def net_down(hosts=NET_HOSTS):
    """Whether the network is down: most of the hosts' names do not resolve."""
    failed = 0
    for h in hosts:
        try:
            socket.getaddrinfo(h, 443)
        except OSError:
            failed += 1
    return failed > len(hosts) // 2


def wait_network(minutes, why, hosts=NET_HOSTS, poll=60):
    """Wait, for at most `minutes` of wall-clock time, until the network is up. True when it is (at once or later)."""
    if not net_down(hosts):
        return True
    log(f"network: down ({why}); waiting up to {minutes} min")
    end = time.time() + minutes * 60
    while time.time() < end:
        time.sleep(poll)
        if not net_down(hosts):
            log("network: back")
            return True
    log(f"network: still down after {minutes} min")
    return False


def publish(note, env, minutes):
    """publish_daily.py, tried again until it succeeds or `minutes` have passed (each try starts afresh from
    origin/main, so a try that failed half-way leaves nothing behind). True when published."""
    end = time.time() + minutes * 60
    tries = 0
    while True:
        tries += 1
        if not subprocess.run([PY, str(BASE_DIR / "scripts" / "publish_daily.py"), "--note", note], check=False,
                              env=env).returncode:
            return True
        left = (end - time.time()) / 60
        if left <= 0:
            log(f"publish: failed {tries} time(s) in {minutes} min; not published")
            return False
        if not (net_down() and wait_network(left, "publish failed")):
            time.sleep(min(300, max(0, end - time.time())))
        log("publish: trying again")


def download(url, dest, tries=6):
    tmp = dest.with_suffix(dest.suffix + ".part")
    for i in range(tries):
        try:
            with requests.get(url, stream=True, timeout=180) as r:
                if r.status_code == 404:
                    return False
                if r.status_code == 403:                # access refused: do not keep asking
                    raise RuntimeError(f"access refused (403): {url}")
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            os.replace(tmp, dest)
            return True
        except requests.RequestException as exc:
            log(f"  retry {i + 1} {url}: {exc}")
    raise RuntimeError(f"download failed: {url}")


def sync_final():
    url = f"{CHC}/global_daily/netcdf/p25/{FINAL.name}"
    try:
        h = requests.head(url, timeout=60)
        h.raise_for_status()
        remote = email.utils.parsedate_to_datetime(h.headers["Last-Modified"]).timestamp()
        if not FINAL.exists() or remote > FINAL.stat().st_mtime + 60:
            log(f"CHIRPS final {YEAR}: updated on server, downloading")
            FINAL.parent.mkdir(parents=True, exist_ok=True)
            download(url, FINAL)
            os.utime(FINAL, (remote, remote))
    except (requests.RequestException, KeyError, RuntimeError) as exc:
        # the CHC server can refuse access for a while (HTTP 403); keep the copy on disk and carry on
        log(f"CHIRPS final {YEAR}: server not reachable ({str(exc)[:120]}); using the copy on disk")
    with xr.open_dataset(FINAL) as ds:
        end = pd.Timestamp(ds.time.values.max()).date()
    log(f"CHIRPS final {YEAR} covers to {end}")
    return end


def sync_prelim(final_end):
    # daily global p05 GeoTIFFs are kept gzipped (~2.4 MB each; ~69 MB unpacked) and read via /vsigzip/
    PRELIM_DIR.mkdir(parents=True, exist_ok=True)
    day, got = final_end + dt.timedelta(days=1), 0
    while day <= dt.date.today():
        name = f"chirps-v2.0.{day:%Y.%m.%d}.tif.gz"
        if not (PRELIM_DIR / name).exists():
            try:
                if not download(f"{CHC}/prelim/global_daily/tifs/p05/{day.year}/{name}", PRELIM_DIR / name):
                    late = (dt.date.today() - day).days
                    if late > 6:                        # CHC publishes within ~2–5 days: a moved or broken address
                        log(f"WARNING CHIRPS preliminary: {day} not on the server ({late} days old; usually 2–5): "
                            f"check {CHC}/prelim/global_daily/tifs/p05/")
                    break                               # not published yet
            except RuntimeError as exc:                 # server refusing access: keep the days already on disk
                log(f"CHIRPS preliminary: server not reachable ({str(exc)[:120]}); using the days on disk")
                break
            got += 1
        day += dt.timedelta(days=1)
    # keep only preliminary days after the final record (final data supersedes them)
    for tif in PRELIM_DIR.glob("chirps-v2.0.*.tif.gz"):
        if dt.datetime.strptime(tif.name[12:22], "%Y.%m.%d").date() <= final_end:
            tif.unlink()
    tifs = sorted(PRELIM_DIR.glob("chirps-v2.0.*.tif.gz"))
    if tifs:
        subprocess.run([PY, str(BASE_DIR / "scripts" / "chirps_prelim_to_p25.py"), str(PRELIM_DIR), str(PRELIM_NC)], check=True)
        end = dt.datetime.strptime(tifs[-1].name[12:22], "%Y.%m.%d").date()
    else:
        PRELIM_NC.unlink(missing_ok=True)
        end = final_end
    log(f"CHIRPS preliminary: {got} new day(s); observations now to {end}")
    return end


def fetch_chirps_v3(env, label):
    """This year's CHIRPS v3 days: Earth Engine first, at most 30 min (16 Nov 2026: a request to Earth Engine, in
    restricted mode after its quota, never returned and held the update for 4 h), then the CHC server directly, at
    most 30 min more; the days on disk are kept when both fail."""
    chirps = [PY, str(BASE_DIR / "scripts" / "fao_download_chirps_v3.py"), "--years", str(YEAR)]
    if run_limited(chirps, 30, env) is None:
        log(f"{label}: CHIRPS v3 from Earth Engine took over 30 min; trying the CHC server")
        if run_limited(chirps + ["--source", "chc"], 30, env) is None:
            log(f"{label}: CHIRPS v3 from the CHC server took over 30 min; previous days kept")


def last_day(path):
    with xr.open_dataset(path) as ds:
        return pd.Timestamp(ds.time.values.max()).date()


def sync_observations(env):
    """The last observed day: CHIRPS v3 (this year's daily file), or v2 (final p25 + preliminary)."""
    if regions.chirps_version() == "v2":
        return sync_prelim(sync_final())
    fetch_chirps_v3(env, "CHIRPS v3")
    path = REGION.chirps_daily(YEAR)
    with xr.open_dataset(path) as ds:
        n_pre = int(ds.source.str.startswith("prelim").sum())
    end = last_day(path)
    log(f"CHIRPS v3 {YEAR}: observations to {end} ({n_pre} preliminary day(s))")
    return end


def run_seasonal(obs_end, force):
    meta_p = OUT_DIR / "run_meta.json"
    meta = json.loads(meta_p.read_text()) if meta_p.exists() else {}
    chirps = regions.chirps_version()
    if meta and not force and meta.get("obs_end") == str(obs_end) and meta.get("chirps", "v2") == chirps:
        log(f"seasonal: already up to date (obs to {obs_end})")
        return False
    obs_end_doy = obs_end.timetuple().tm_yday
    lead0_doy = dt.date(YEAR, INIT_MONTH, 1).timetuple().tm_yday
    extra = [str(f) for f in REGION.chirps_obs(YEAR) if f.exists()]
    cmd = [PY, str(BASE_DIR / "scripts" / "process_ecmwf_september.py"), "--init-month", str(INIT_MONTH),
           "--win-doy-start", str(WIN_START), "--win-doy-end", str(WIN_END),
           "--ecmwf-dir", str(ECMWF_DIR), "--out-dir", str(OUT_DIR), "--chirps-extra", *extra]
    if obs_end_doy >= WIN_START:
        cmd += ["--obs-lead-doy", str(lead0_doy), "--obs-end-doy", str(max(obs_end_doy, lead0_doy - 1))]
    log(f"seasonal: SEAS5 {YEAR}-{INIT_MONTH:02d}-01 init + {REGION.chirps_label} observations to {obs_end} → {OUT_DIR.name}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(OUT_DIR / "process.log", "w", encoding="utf-8") as f:
        subprocess.run(cmd, check=True, stdout=f, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    meta_p.write_text(json.dumps({"init": f"{YEAR}-{INIT_MONTH:02d}-01", "obs_end": str(obs_end), "obs_end_doy": obs_end_doy,
                                  "chirps": chirps, "updated": dt.datetime.now().isoformat(timespec="seconds")}, indent=1))
    return True


# The fixed 1 Oct runs (ECMWF_SEAS5_OCTOBER_PIPELINE.md): rebuilt with their onset rules when the CHIRPS record
# changes (their climatology, terciles and bias correction come from it); stamp: <run>/chirps_record.json
FIXED_RUNS = {
    "ecmwf_oct": ["--win-doy-start", "274"],                                   # OND window
    "ecmwf_oct_obs": ["--win-doy-start", "244", "--obs-lead-doy", "274"],      # observed September + forecast
}


def refresh_fixed_runs(env):
    """Rebuild the fixed 1 Oct runs made from another CHIRPS record; True when any was."""
    chirps, done = regions.chirps_version(), False
    for name, args in FIXED_RUNS.items():
        out = BASE_DIR / "outputs" / name
        stamp = out / "chirps_record.json"
        old = json.loads(stamp.read_text()).get("chirps", "v2") if stamp.exists() else "v2"
        if old == chirps:
            continue
        log(f"seasonal: {name} was made from CHIRPS {old}; rebuilding from {REGION.chirps_label}")
        extra = [str(f) for f in REGION.chirps_obs(YEAR) if f.exists()] if "--obs-lead-doy" in args else []
        cmd = [PY, str(BASE_DIR / "scripts" / "process_ecmwf_september.py"), "--init-month", "10", *args,
               "--win-doy-end", "365", "--ecmwf-dir", str(ECMWF_DIR), "--out-dir", str(out)]
        if extra:
            cmd += ["--chirps-extra", *extra]
        out.mkdir(parents=True, exist_ok=True)
        with open(out / "process.log", "w", encoding="utf-8") as f:
            subprocess.run(cmd, check=True, stdout=f, stderr=subprocess.STDOUT, env=env)
        subprocess.run([PY, str(BASE_DIR / "scripts" / "onset_rules.py"), str(out)], check=True, env=env)
        stamp.write_text(json.dumps({"chirps": chirps, "updated": dt.datetime.now().isoformat(timespec="seconds")}, indent=1))
        done = True
    return done


def update_forecast_runs(env):
    """Forecast runs joining weather forecasts to the seasonal forecast, one per model and run date, with every
    onset / cessation method (forecast_runs.py → backend/forecast_runs/): ECMWF ENS + extended range and NOAA GEFS
    35-day (Sub-seasonal view), and each medium-range model (Medium-range view). The latest run of each model is
    built, and the runs of days the update missed (PC off, a source down) are filled in afterwards: ENS from
    ECMWF's AWS mirror, the medium-range models from Open-Meteo's archive of past runs, GEFS from dynamical.org."""
    scripts = BASE_DIR / "scripts"
    if subprocess.run([PY, str(scripts / "fetch_ecmwf_extended.py")], env=env).returncode:
        log("extended range: download failed, using the runs already on disk")
    for back in range(1, GAP_DAYS + 1):
        d = dt.date.today() - dt.timedelta(days=back)
        if d < FIRST_RUN:
            continue
        ens, nwp = BASE_DIR / "data" / "ecmwf_ens" / f"ens_tp_{d:%Y%m%d}00_kenya.nc", BASE_DIR / "data" / "nwp" / f"nwp_{d:%Y%m%d}.csv"
        if not ens.exists():
            log(f"ENS {d}: missed; fetching it now")
            subprocess.run([PY, str(scripts / "fetch_ecmwf_ens.py"), "--date", f"{d:%Y%m%d}"], env=env)
        have = set(pd.read_csv(nwp, usecols=["model"]).model) if nwp.exists() else set()
        missing = [m for m in NWP_MODELS if m not in have]
        if missing:
            log(f"medium-range {d}: missed {', '.join(missing)}; filling from the archive of past runs")
            subprocess.run([PY, str(scripts / "fetch_nwp_direct.py"), "--archive", "--date", f"{d:%Y%m%d}", "--models", *missing], env=env)
    if subprocess.run([PY, str(scripts / "fetch_gefs_35day.py"), "--days-back", str(GAP_DAYS)], env=env).returncode:
        log("GEFS 35-day: download failed, using the runs already on disk")
    subprocess.run([PY, str(scripts / "forecast_runs.py")], check=True, env=env)


CROP_MINUTES = 240   # the crop outlook's time limit (crop_engine.run_all --minutes)


def update_crop_outlook(env, minutes=CROP_MINUTES):
    """Experimental crop outlook (crop_engine/, CROP_ENGINE.md): AquaCrop at the monitored sites for every forecast
    run → outputs/crop_engine/, and the Crop outlook tab's copy → frontend/public/tracker/data/crop/ (published). One
    process per source, so memory is released between runs. Skipped when AquaCrop is not installed; at most CROP_MINUTES;
    never stops the daily update."""
    import importlib.util
    if not importlib.util.find_spec("aquacrop"):
        log("crop outlook: AquaCrop not installed (pip install aquacrop); skipped")
        return 0
    try:
        # run_all keeps CROP_MINUTES itself (it stops its own child); this outer limit is only a safety net.
        # With WOFOST beside AquaCrop each run is ~11 min (AquaCrop ~5, WOFOST ~6), ~100 min for 9 runs; a benchmark
        # rebuild adds ~20 min, and with little free memory a run can take ~26 min (9 Nov 2026: 3 runs left out at 180)
        rc = run_limited([PY, "-m", "crop_engine.run_all", "--workers", "1", "--minutes", str(minutes)], minutes + 10,
                         env, cwd=BASE_DIR)
        if rc is None:
            log(f"crop outlook: took over {minutes + 10} min; stopped, previous results kept")
        elif rc:
            log(f"crop outlook: some runs failed or were stopped (exit {rc}); their previous results kept")
        return rc
    except OSError as exc:
        log(f"crop outlook: could not start ({exc}); previous results kept")
        return 1


def update_fao(env):
    """FAO water balance (fao_water_balance.py): fetch new CHIRPS v3 days (Earth Engine, then CHC preliminary; the CHC
    server alone when Earth Engine takes over 30 min) and the latest ERA5-Land ET0 (Earth Engine; at most 45 min —
    days ERA5-Land does not have yet use the ET0 climatology), then re-run this season's observed water balance and the "+ latest obs" forecast when CHIRPS v3
    has advanced. Returns True when re-run."""
    hist = BASE_DIR / "outputs" / "fao_wb" / "historical" / "fao_wb_seasons.nc"
    if not hist.exists():
        log("FAO water balance: no historical run yet (python scripts/fao_water_balance.py historical); skipped")
        return False
    if regions.chirps_version() == "v2":              # with v3 the platform's record is fetched first (sync_observations)
        fetch_chirps_v3(env, "FAO water balance")
    if run_limited([PY, str(BASE_DIR / "scripts" / "fao_era5land_gee.py"), "--years", str(YEAR)], 45, env) is None:
        log("FAO water balance: ERA5-Land (Earth Engine) took over 45 min; ET0 climatology fills the latest days")
    v3 = REGION.chirps_v3(YEAR)
    with xr.open_dataset(v3) as ds:
        last = str(pd.Timestamp(ds.time.values[-1]).date())
    meta_p = BASE_DIR / "outputs" / "fao_wb" / "run_meta.json"
    old = json.loads(meta_p.read_text()) if meta_p.exists() else {}
    chirps = regions.chirps_version()
    if (old.get("chirps_v3_end") == last and old.get("chirps", "v2") == chirps
            and (OUT_DIR / "fao_wb_agricultural" / "method.json").exists()):
        log(f"FAO water balance: already up to date (CHIRPS v3 to {last})")
        return False
    fw = str(BASE_DIR / "scripts" / "fao_water_balance.py")
    if old.get("chirps", "v2") != chirps:              # another CHIRPS record: every year's water balance again
        log(f"FAO water balance: CHIRPS record changed ({old.get('chirps', 'v2')} → {chirps}); rebuilding every year")
        subprocess.run([PY, fw, "historical"], check=True, env=env)
    else:
        subprocess.run([PY, fw, "historical", "--years", str(YEAR)], check=True, env=env)
    subprocess.run([PY, fw, "forecast", str(OUT_DIR)], check=True, env=env)
    meta_p.write_text(json.dumps({"chirps_v3_end": last, "chirps": chirps, "updated": dt.datetime.now().isoformat(timespec="seconds")}, indent=1))
    log(f"FAO water balance: CHIRPS v3 to {last}; season so far and the latest-obs forecast updated")
    return True


def stay_awake():
    """Ask Windows not to sleep or enter Modern Standby, and to keep the display on, until this process ends (the
    request is released with it). On a Modern Standby laptop the system goes into standby when the display turns off
    for being idle: on 24 Nov 2026 that suspended the update for 2 h 15 min mid-crop-outlook. Closing the lid still
    puts the PC in standby."""
    if os.name != "nt":
        return
    try:
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x00000001, 0x00000002
        if not ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED):
            log("stay awake: the request was refused; the PC may sleep during the update")
    except Exception as exc:                          # never stop the update for this
        log(f"stay awake: not available ({exc})")


def fetch_live(env, no_ens, products, has_ee, obs_end):
    """The day's network steps: the ECMWF ENS outlook, the multi-model 10-16 day forecasts, the forecast runs, the
    real-time satellite rainfall, the cropland greenness and the Sentinel-2 index series; each keeps the previous data when it fails. Returns
    whether the network was down after any of them (main then runs them again once it is back)."""
    down = False

    def note():
        nonlocal down
        down = down or net_down()

    rt = str(BASE_DIR / "scripts" / "realtime_rain.py")
    if not no_ens:
        # a failed download (slow or unreachable data.ecmwf.int) keeps the previous run instead of stopping the update
        if subprocess.run([PY, str(BASE_DIR / "scripts" / "fetch_ecmwf_ens.py")], env=env).returncode:
            log("ENS: download failed, using the latest run already on disk")
            note()
        ens = sorted((BASE_DIR / "data" / "ecmwf_ens").glob("ens_tp_*_kenya.nc"))[-1]
        subprocess.run([PY, str(BASE_DIR / "scripts" / "agro_onset.py"), "ens", str(ens), str(OUT_DIR)], check=True, env=env)

    # Multi-model 10–16 day forecasts downloaded directly from ECMWF, NOAA, ECCC, DWD and the Met Office
    # (00 UTC run); any model that cannot be reached is filled from Open-Meteo
    subprocess.run([PY, str(BASE_DIR / "scripts" / "fetch_nwp_direct.py")], check=False, env=env)
    note()
    # forecast runs (Sub-seasonal and Medium-range views); must not stop the daily update
    try:
        update_forecast_runs(env)
    except Exception as exc:
        log(f"forecast runs: failed ({str(exc)[:160]}); previous runs kept")
    note()
    subprocess.run([PY, rt, "sync", "--start", f"{YEAR}-09-01", "--products", *products], check=False, env=env)
    note()
    subprocess.run([PY, rt, "monitor", "--since", f"{YEAR}-10-01"], check=False, env=env)
    subprocess.run([PY, rt, "verify", "--ref", "chirps", "--periods", f"{YEAR - 1}-10-01:{YEAR - 1}-12-31",
                    f"{YEAR}-09-01:{obs_end}"], check=False, env=env)

    # cropland greenness per cell, the last 16 days against past years (Sentinel-2, Earth Engine) for My farms; at
    # most 20 min (a request in restricted mode can hang); the previous veg.csv stays when it fails
    if has_ee:
        rc = run_limited([PY, str(BASE_DIR / "scripts" / "veg_anomaly.py")], 20, env)
        if rc is None:
            log("vegetation anomaly: Earth Engine took over 20 min; previous veg.csv kept")
            note()
        elif rc:
            log(f"vegetation anomaly: failed (exit {rc}); previous veg.csv kept")
            note()
        # the twelve Sentinel-2 indices of each site and farm boundary file (data/farms/), view by view since 2019, for
        # the time series of My farms and the Crop outlook tab; the first run makes the past years, later runs only
        # the last weeks; at most 25 min of Earth Engine (it goes on the next day from where it stopped, so running
        # it again after a network failure is safe)
        rc = run_limited([PY, str(BASE_DIR / "scripts" / "s2_index_series.py"), "--max-minutes", "25"], 30, env)
        if rc is None:
            log("vegetation index series: took over 30 min; previous series kept")
            note()
        elif rc:
            log(f"vegetation index series: failed (exit {rc}); previous series kept")
            note()
    return down


# AI-model point rainfall forecasts for Ethiopia (NOAA AIGEFS/AIGFS/HGEFS, ECMWF AIFS/AIFS ENS via Open-Meteo), kept in
# their own project (AI_RAIN_DIR) and run from there; outputs stay in AI_RAIN_DIR/outputs/<date>/, nothing is published.
# The daily run builds the archive of issued forecasts that their calibration against CHIRPS needs (Open-Meteo keeps
# about 3 months of past ensemble runs, NOMADS 2 days).
AI_RAIN_DIR = Path(os.environ.get("AI_RAIN_DIR", r"D:/AI-Subseasonal-Products"))
AI_RAIN_MINUTES = 15


def update_ai_rain(env):
    """Stations + zones from the AI models; returns the exit code (None = stopped at the time limit, 0 when skipped)."""
    if not (AI_RAIN_DIR / "ai_rain" / "run.py").exists():
        log(f"AI rainfall (Ethiopia): {AI_RAIN_DIR} not found; skipped")
        return 0
    rc = run_limited([PY, "-m", "ai_rain.run"], AI_RAIN_MINUTES, env, cwd=AI_RAIN_DIR)
    if rc is None:
        log(f"AI rainfall (Ethiopia): took over {AI_RAIN_MINUTES} min; stopped")
    elif rc:
        log(f"AI rainfall (Ethiopia): failed (exit {rc})")
    else:
        log("AI rainfall (Ethiopia): done")
    return rc


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-ens", action="store_true")
    ap.add_argument("--publish", action="store_true", help="push the refreshed data to origin/main (live platform)")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    stay_awake()
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}

    obs_end = sync_observations(env)
    changed = run_seasonal(obs_end, a.force)
    fixed_changed = refresh_fixed_runs(env)
    if changed or not (OUT_DIR / "agro_onset" / "rule.json").exists():
        subprocess.run([PY, str(BASE_DIR / "scripts" / "agro_onset.py"), "seasonal", str(OUT_DIR)], check=True, env=env)
    # the hosted API reads the October runs (incl. this one) from backend/demo_short_rains_extra.npz
    if changed or fixed_changed or not (BASE_DIR / "backend" / "demo_short_rains_extra.npz").exists():
        subprocess.run([PY, str(BASE_DIR / "scripts" / "pack_short_rains_demo.py")], check=True, env=env)
    # seasonal rainfall statistics (Rainfall Terciles view): total, wet / dry days, intensity, spells
    if changed or fixed_changed or not (BASE_DIR / "backend" / "rain_stats.npz").exists():
        subprocess.run([PY, str(BASE_DIR / "scripts" / "rainfall_stats.py")], check=False, env=env)
    # Agri onset / cessation rules 1–3 for the platform's Method selector (PET climatology built once) and the
    # FAO water balance, packed for the backend, then every site's comparison across initializations and methods
    rules_missing = not all((OUT_DIR / f"icpac_rule{k}" / "rule.json").exists() for k in (1, 2, 3))
    try:
        fao_changed = update_fao(env)
    except Exception as exc:                            # the FAO module must not stop the daily update
        log(f"FAO water balance: failed ({str(exc)[:160]}); previous FAO outputs kept")
        fao_changed = False
    if changed or rules_missing or fao_changed or fixed_changed:
        if changed or rules_missing:
            if not (BASE_DIR / "data" / "worldclim" / "pet_mhargreaves_clim_kenya.nc").exists():
                subprocess.run([PY, str(BASE_DIR / "scripts" / "pet_hargreaves.py")], check=True, env=env)
            subprocess.run([PY, str(BASE_DIR / "scripts" / "onset_rules.py"), str(OUT_DIR)], check=True, env=env)
        subprocess.run([PY, str(BASE_DIR / "scripts" / "pack_onset_rules.py")], check=True, env=env)
        subprocess.run([PY, str(BASE_DIR / "scripts" / "track_site_inits.py"), "--all-kenya"], check=False,
                       env={**env, "LOAD_BC_DAILY": "0"})

    # Real-time satellite rainfall (ARC2, TAMSAT, PDIR-Now; IMERG when ~/.netrc has an Earthdata login):
    # fetch missing days since 1 Sep, monitor since 1 Oct, verify against CHIRPS (final Sep + prelim Oct)
    import netrc
    try:
        has_earthdata = bool(netrc.netrc().authenticators("urs.earthdata.nasa.gov"))
    except (FileNotFoundError, netrc.NetrcParseError):
        has_earthdata = False
    products = ["arc2", "tamsat", "pdirnow"] + (["imerg", "imerg_early"] if has_earthdata else [])
    # IMERG and GSMaP through Google Earth Engine when it is set up (earthengine-api installed, authenticated,
    # project in EE_PROJECT or ~/.config/earthengine/project.txt)
    import importlib.util
    ee_cfg = Path.home() / ".config" / "earthengine"
    has_ee = bool(importlib.util.find_spec("ee") and (ee_cfg / "credentials").exists()
                  and (os.environ.get("EE_PROJECT") or (ee_cfg / "project.txt").exists()))
    if has_ee:
        products += ["imerg_gee", "gsmap_gee"]
    # the network steps, run again once the network is back if it was down during them (4 Dec 2026)
    trouble = fetch_live(env, a.no_ens, products, has_ee, obs_end)
    if trouble and wait_network(NET_WAIT_DOWNLOADS, "downloads failed while it was down"):
        log("network: running the downloads again")
        fetch_live(env, a.no_ens, products, has_ee, obs_end)
    # AI-model rainfall for Ethiopia: must not stop the daily update; tried once more when the network was down
    try:
        if update_ai_rain(env) and net_down() and wait_network(NET_WAIT_DOWNLOADS, "AI rainfall failed"):
            update_ai_rain(env)
    except Exception as exc:
        log(f"AI rainfall (Ethiopia): failed ({str(exc)[:160]})")

    subprocess.run([PY, str(BASE_DIR / "scripts" / "site_report.py"), "--seasonal-dir", str(OUT_DIR)], check=True, env=env)
    subprocess.run([PY, str(BASE_DIR / "scripts" / "export_dashboard_data.py")], check=False, env=env)
    subprocess.run([PY, str(BASE_DIR / "scripts" / "build_results_report.py")], check=False, env=env)
    subprocess.run([PY, str(BASE_DIR / "scripts" / "build_tracker_page.py")], check=False, env=env)   # platform tab
    try:
        r = requests.post(f"{API}/api/pipeline/reload", timeout=600)
        log(f"backend reload: {r.status_code}")
    except requests.RequestException:
        log("backend not running (no reload needed)")
    # when this update completed and what it covers: the dashboard shows it next to the results
    status = {"last_update": dt.datetime.now().astimezone().isoformat(timespec="minutes"), "obs_end": str(obs_end),
              "observations": REGION.chirps_label, "schedule": "daily"}
    (BASE_DIR / "backend" / "data_status.json").write_text(json.dumps(status, indent=1) + "\n", encoding="utf-8")
    if a.publish:
        publish(f"observations to {obs_end}", env, PUBLISH_MINUTES)
    # crop outlook last (it can take an hour on a busy PC): the forecasts above are already published; its tab data
    # goes out in a second, crop-only publish. It downloads weather (ERA5-Land, Open-Meteo), so it waits for the
    # network, and the runs that failed while the network was down run again once it is back (the runs already made
    # are skipped)
    trouble = trouble or net_down()
    wait_network(NET_WAIT_CROP, "the crop outlook downloads weather")
    t0 = time.time()
    rc = update_crop_outlook(env)
    if rc and (trouble or net_down()) and wait_network(NET_WAIT_CROP, "crop runs failed"):
        left = CROP_MINUTES - (time.time() - t0) / 60
        log("crop outlook: running the failed runs again")
        update_crop_outlook(env, max(60, int(left)))
    # crop runs for the farms saved online (My farms): the backend's queue, results posted back; skipped without the
    # batch token (FARM_BATCH_TOKEN or ~/.config/cai/farm_batch_token); at most 30 min, never stops the update
    import importlib.util as _iu
    if _iu.find_spec("aquacrop"):
        rc = run_limited([PY, "-m", "crop_engine.farms"], 30, env, cwd=BASE_DIR)
        if rc is None:
            log("farm crop runs: took over 30 min; stopped")
        elif rc:
            log(f"farm crop runs: failed (exit {rc})")
    if a.publish:
        publish(f"crop outlook, observations to {obs_end}", env, PUBLISH_FINAL_MINUTES)
    log("update complete")


if __name__ == "__main__":
    main()

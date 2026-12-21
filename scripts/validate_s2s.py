#!/usr/bin/env python3
"""
validate_s2s.py
---------------
Independent validation of every blended sub-seasonal (S2S) and medium-range forecast configuration
(blend_subseasonal.py, forecast_runs.py) against CHIRPS, with explicit verdicts (S2S_VALIDATION.md).

Parts (--parts, default all):
  reforecast   ECMWF extended-range reforecasts (data/ecmwf_s2s_reforecast: 7 model-version dates 1 Oct - 17 Nov,
               2006-2025, 10 members, 46 days, 1.5 deg). Every start is bias-corrected exactly as the blend corrects a
               real-time run started that day (Blender.correct_ext: the reforecasts of the dates within REFC_MAX_GAP
               days, leads L +/- REFC_LEAD_WINDOW, quantile-mapped to CHIRPS on the same valid days), except that the
               year being verified is left out of the mapping (leave-one-year-out). Configurations: "raw" (the
               reforecast on the 0.25 deg grid, nearest 1.5 deg cell, no correction), "bc" (the blend's reforecast
               mapping), "ens" (lead weeks 1-2 as ENS days 1-15 are corrected since Dec 2026, Blender.correct_ens:
               ENS at the reforecasts' 1.5 deg points, then the reforecast mapping by lead from the run date; on the
               reforecasts, already at those points, this is bc's mapping at leads 1-14, scored on its own so the
               verdict names what ENS gets) and "prov" (lead weeks 1-2 with the provisional SEAS5 mapping,
               Blender.correct, the year left out where it is a SEAS5 calibration year: how ENS days 1-15 were
               corrected before Dec 2026, and GEFS and the medium-range models still are).
  gefs         NOAA GEFSv12 reforecasts (fetch_gefs_reforecast.py: the Wednesday run nearest 1 Nov, 2000-2019, a few
               members, 35 days) with the provisional SEAS5 mapping the blend applies to GEFS (leave-one-year-out).
  realtime     Every run of backend/forecast_runs/index.json whose input is still on disk: its joined daily rain
               rebuilt with blend_subseasonal.Blender (observations to the day before the run, so every day from the
               run date is the forecast as joined), scored against CHIRPS 2026 by lead week and days 1-5 / 6-10, beside
               the parent SEAS5-only run (Oct 01 + latest obs) on the same days.
  crop         The sub-seasonal crop hindcast (crop_engine/hindcast_s2s.py, outputs/crop_engine/verification/
               hindcast_s2s.json): per site, crop and start, the forecast's and the observations-only reference's
               scores with bootstrap intervals and their difference.
Scores (s2s_skill.py): weekly rainfall totals per 0.25 deg cell, over Kenya land and the Short Rains (OND) mask;
tercile RPSS and CRPSS against the CHIRPS climatology of the same calendar window (1993-2025 without the verified
year), ROC area of below / above normal, correlation of the area-mean ensemble-mean anomaly, reliability; 90%
bootstrap intervals over whole years (real time: over calendar weeks).

Output: <out> (default outputs/verification/s2s_validation.json) and, with --summary, the compact verdicts the
dashboard reads (config/s2s_verification.json: forecast_runs.py index, crop_engine/dashboard.py).
Usage:
  python scripts/validate_s2s.py --base D:/repo --parts reforecast realtime crop --workers 2
  python scripts/validate_s2s.py --base D:/repo --parts summary          # verdicts from the results on disk
"""
import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

import numpy as np
import xarray as xr

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import s2s_skill as sk  # noqa: E402

WINDOWS = [("1", 1, 7), ("2", 8, 14), ("3", 15, 21), ("4", 22, 28), ("5", 29, 35), ("6", 36, 42),
           ("3-4", 15, 28), ("5-6", 29, 42)]
RT_WINDOWS = [("d1-5", 1, 5), ("d6-10", 6, 10)] + WINDOWS[:5]          # real time: lead days from the run date
PROV_WEEKS = 2                                                           # "prov": ENS's days 1-15 ~ lead weeks 1-2
ENS_WEEKS = 2                                                            # "ens": ENS's days 1-15 ~ lead weeks 1-2
CLIM_YEARS = range(1993, 2026)
MASKS = ("kenya", "ond")
SUMMARY = REPO / "config" / "s2s_verification.json"
DOC = "S2S_VALIDATION.md"


def log(m):
    print(f"[{dt.datetime.now():%H:%M:%S}] validate: {m}", flush=True)


def week_no(name):
    return int(name) if name.isdigit() else None


# -- grid, masks, CHIRPS ------------------------------------------------------------------------------------------
def load_grid(base):
    """Target 0.25 deg grid and land cells of the Short Rains runs (the blend's mask), and the OND mask over them."""
    q = xr.open_dataarray(base / "outputs" / "ecmwf_oct_obs_latest" / "chirps_Q_bar.nc")
    lat, lon, lm = q.lat.values, q.lon.values, np.isfinite(q.values)
    ond = np.load(REPO / "backend" / "demo_data.npz")["mask_kenya_ond"].astype(bool)
    return lat, lon, lm, {"kenya": np.ones(int(lm.sum()), bool), "ond": ond[lm]}


def load_chirps(base, lat, lon, lm):
    """CHIRPS on the land cells: the 1993-2025 record (the blend's training data) and the record with this year's
    observed days appended (truth and climatology). -> (hist_idx {date: row}, hist (day, cell), all_idx, all)."""
    import regions
    r = regions.get("kenya")
    hist_p = base / r.chirps_hist.relative_to(regions.BASE_DIR)
    with xr.open_dataset(hist_p) as ds:
        h = ds["precip"].reindex(lat=lat, lon=lon, method="nearest")
        t = [d.date() for d in h.time.to_index()]
        hv = h.values[:, lm].astype(np.float32)
    hist_idx = {d: i for i, d in enumerate(t)}
    extra_t, extra_v = [], []
    for p in r.chirps_obs(dt.date.today().year):
        p = base / p.relative_to(regions.BASE_DIR)
        if not p.exists():
            continue
        with xr.open_dataset(p) as ds:
            da = ds["precip"]
            da = da.rename({k: v for k, v in {"latitude": "lat", "longitude": "lon"}.items() if k in da.dims})
            da = da.reindex(lat=lat, lon=lon, method="nearest")
            for d, v in zip(da.time.to_index(), da.values[:, lm]):
                if d.date() not in hist_idx and d.date() not in extra_t and np.isfinite(v).any():
                    extra_t.append(d.date())
                    extra_v.append(v.astype(np.float32))
    all_v = np.concatenate([hv, np.array(extra_v, np.float32).reshape(-1, hv.shape[1])])
    all_idx = {**hist_idx, **{d: len(t) + i for i, d in enumerate(extra_t)}}
    return hist_idx, hv, all_idx, all_v


def window_totals(daily, windows, lead_axis):
    """Totals over each window's lead days (1-based, inclusive) -> new axis in place of lead_axis (NaN if any day is)."""
    d = np.moveaxis(daily, lead_axis, 0)
    out = np.stack([d[a - 1:b].sum(axis=0) if b <= d.shape[0] else np.full(d.shape[1:], np.nan) for _, a, b in windows])
    return np.moveaxis(out, 0, lead_axis)


def obs_windows(all_idx, all_v, start, windows):
    """Observed totals (window, cell) of the windows from start (lead day 1 = start)."""
    n = max(b for _, _, b in windows)
    rows = [all_idx.get(start + dt.timedelta(days=k)) for k in range(n)]
    daily = np.stack([all_v[r] if r is not None else np.full(all_v.shape[1], np.nan, np.float32) for r in rows])
    return window_totals(daily, windows, 0)


def clim_windows(all_idx, all_v, md, windows, years=CLIM_YEARS):
    """{year: (window, cell)} observed totals of the windows starting on month-day md of each climatology year."""
    out = {}
    for y in years:
        try:
            s = dt.date(y, md[0], md[1])
        except ValueError:
            continue
        out[y] = obs_windows(all_idx, all_v, s, windows)
    return out


def sample_scores(fc, obs, clim, ref=None):
    """fc (member, cell), obs (cell,), clim (year, cell) -> per-cell samples for s2s_skill.unit_stats; ref (member,
    cell): a second forecast as the reference instead of climatology (RPS and CRPS of ref returned as *_cl)."""
    t33, t67 = sk.tercile_edges(clim)
    cat = sk.categories(obs, t33, t67)
    cat = np.where(t67 > t33, cat, -1)                       # no tercile forecast where the edges tie (dry weeks)
    p = sk.tercile_probs(fc, t33, t67)
    pc = sk.clim_probs(clim, t33, t67) if ref is None else sk.tercile_probs(ref, t33, t67)
    ok_f = np.isfinite(fc).all(axis=0)
    c_f = np.where(ok_f, sk.crps_ensemble(np.nan_to_num(fc), obs), np.nan)
    c_c = sk.crps_ensemble(clim, obs) if ref is None else sk.crps_ensemble(ref, obs)
    cat = np.where(ok_f, cat, -1)
    return {"rps_fc": sk.rps(p, cat), "rps_cl": sk.rps(pc, cat), "crps_fc": c_f, "crps_cl": c_c,
            "p_bn": p[0], "p_an": p[2], "cat": cat}


def merge_samples(lst):
    return {k: np.concatenate([np.ravel(s[k]) for s in lst]) for k in lst[0]}


def summarize(units, n_boot, extra=None):
    """units {unit key: unit_stats} -> scores with intervals, reliability, sample sizes."""
    keys = sorted(units)
    us = [units[k] for k in keys]
    if not us:
        return None
    b = sk.bootstrap(us, n_boot=n_boot)
    tot = {k: sum(u[k] for u in us) for k in us[0]}
    out = {"scores": b, "n_units": len(us), "n_samples": int(tot["n_crps"]), "n_tercile_samples": int(tot["n_rps"]),
           "reliability_bn": sk.reliability_from_hist(tot["roc_bn"]), "reliability_an": sk.reliability_from_hist(tot["roc_an"])}
    if "corr" in tot:
        out["n_corr_pairs"] = int(tot["corr"][0])
    out.update(extra or {})
    return out


# -- part 1: ECMWF extended-range reforecasts -----------------------------------------------------------------------
_W = {}


def _refc_init(base, prov):
    """Worker state: reforecasts (1.5 deg), their nearest cell for every land cell (as Blender's reindex), CHIRPS,
    and for "prov" the SEAS5 calibration hindcasts and CHIRPS by day of year (as Blender.correct)."""
    import blend_subseasonal as bs
    lat, lon, lm, masks = load_grid(base)
    refc = {}
    parent = None
    for p in sorted((base / "data" / "ecmwf_s2s_reforecast").glob("refc_tp_*_kenya.nc")):
        d = dt.datetime.strptime(p.stem.split("_")[2], "%Y%m%d").date()
        with xr.open_dataarray(p) as da:
            if parent is None:
                code = xr.DataArray(np.arange(da.lat.size * da.lon.size).reshape(da.lat.size, da.lon.size),
                                    coords={"lat": da.lat.values, "lon": da.lon.values}, dims=("lat", "lon"))
                parent = code.reindex(lat=lat, lon=lon, method="nearest").values[lm].astype(int)
            refc[d] = (da.hyear.values.astype(int), da.values.reshape(*da.shape[:3], -1).astype(np.float32))
    hist_idx, hist, all_idx, all_v = load_chirps(base, lat, lon, lm)
    _W.update(base=base, lat=lat, lon=lon, lm=lm, refc=refc, parent=parent, hist_idx=hist_idx, hist=hist,
              all_idx=all_idx, all_v=all_v, bs=bs, prov=None)
    if prov:
        n_lead = 70                                                   # Oct 1 -> 9 Dec: valid days of weeks 1-2, GEFS
        _W["prov"] = (seas5_raw_land(bs, base, lat, lon, lm, n_lead), chirps_doy_land(bs, base, lat, lon, lm))


def seas5_raw_land(bs, base, lat, lon, lm, n_lead):
    """blend_subseasonal.load_seas5_raw on the land cells only, one year at a time (a third of its memory):
    (year, member, lead day, cell) mm/day."""
    out = []
    for yr in bs.CAL_YEARS:
        with xr.open_dataset(base / "data" / "seasonal_pr_downloads_ke" / "ecmwf_oct" / f"ecmwf_{yr}10_d01.nc") as ds:
            tp = ds["tp"]
            if "forecast_reference_time" in tp.dims:
                tp = tp.squeeze("forecast_reference_time")
            tp = tp.isel({tp.dims[0]: slice(0, bs.N_MEMBERS), tp.dims[1]: slice(0, n_lead + 1)})
            v = tp.reindex(latitude=lat, longitude=lon, method="nearest").values[:bs.N_MEMBERS, :n_lead][..., lm]
        d = np.diff(v, axis=1, prepend=0.0)
        out.append(np.clip(d, 0, None).astype(np.float32) * 1000.0)       # cumulative m -> mm/day
    return np.stack(out)


def chirps_doy_land(bs, base, lat, lon, lm):
    """blend_subseasonal.chirps_daily on the land cells: (calibration year, day-of-year index 0..365, cell)."""
    import regions
    with xr.open_dataset(base / regions.get("kenya").chirps_hist.relative_to(regions.BASE_DIR)) as ds:
        ds = ds.reindex(lat=lat, lon=lon, method="nearest")
        t = ds.time.to_index()
        arr = np.full((len(bs.CAL_YEARS), 366, int(lm.sum())), np.nan, np.float32)
        for yi, yr in enumerate(bs.CAL_YEARS):
            m = t.year == yr
            arr[yi, t[m].dayofyear.values - 1] = ds["precip"].values[m][:, lm]
    return arr


def _prov_transfer(cache, d26, excl, cell):
    """Blender.correct's mapping for the 2026 valid day d26 at a land cell, the calibration year excl left out."""
    bs = _W["bs"]
    raw, ch = _W["prov"]
    if cache.get("__excl__", "none") != excl:                    # a few hundred MB if kept for every left-out year
        cache.clear()
        cache["__excl__"] = excl
    key = (d26, cell)
    if key not in cache:
        keep = np.array([y != excl for y in bs.CAL_YEARS])
        li, dd = (d26 - dt.date(2026, 10, 1)).days, d26.timetuple().tm_yday - 1
        c = ch[keep, max(0, dd - bs.QM_DOY_WINDOW):min(366, dd + bs.QM_DOY_WINDOW + 1), cell].ravel()
        s = raw[keep, :, li, cell].ravel()
        cache[key] = bs._build_qm_transfer(c[~np.isnan(c)], s[~np.isnan(s)])
    return cache[key]


def refc_one(m):
    """One reforecast model-version date m: weekly totals of raw, bc and prov members and of the observations for
    every hindcast year, and the CHIRPS climatology of the same windows."""
    bs = _W["bs"]
    refc, parent, hist_idx, hist = _W["refc"], _W["parent"], _W["hist_idx"], _W["hist"]
    hyears, V = refc[m]
    n_lead = V.shape[2]
    near = [m2 for m2 in refc if abs((m2 - m).days) <= bs.REFC_MAX_GAP]
    n_cell = len(parent)
    res = {"date": str(m), "near": [str(x) for x in near], "years": hyears.tolist(), "raw": [], "bc": [], "ens": [],
           "prov": [], "obs": []}
    t0 = time.time()
    cache = {}
    for yi, y in enumerate(hyears):
        raw = V[yi][:, :, parent]                                      # (member, lead, cell) nearest 1.5 deg cell
        bc = np.empty_like(raw)
        for L in range(1, n_lead + 1):
            lo, hi = max(1, L - bs.REFC_LEAD_WINDOW), L + bs.REFC_LEAD_WINDOW
            s_pool, c_rows = [], []
            for m2 in near:
                hy2, V2 = refc[m2]
                keep = hy2 != y                                        # leave the verified year out
                s_pool.append(V2[keep][:, :, lo - 1:hi].reshape(-1, V2.shape[-1]))
                for y2 in hy2[keep]:
                    start = dt.date(int(y2), m2.month, m2.day)
                    c_rows += [hist_idx.get(start + dt.timedelta(days=k - 1)) for k in range(lo, min(hi, V2.shape[2]) + 1)]
            s_pool = np.concatenate(s_pool)
            c_pool = hist[[r for r in c_rows if r is not None]]
            for c in range(n_cell):
                cp, sp = c_pool[:, c], s_pool[:, parent[c]]
                bc[:, L - 1, c] = bs._build_qm_transfer(cp[~np.isnan(cp)], sp[~np.isnan(sp)])(raw[:, L - 1, c])
        res["raw"].append(window_totals(raw, WINDOWS, 1))
        res["bc"].append(window_totals(bc, WINDOWS, 1))
        # ENS days 1-15 (Blender.correct_ens): the field at the reforecasts' 1.5 deg points (blend_subseasonal.
        # to_points: the identity here, the reforecasts are those points), then the reforecast mapping by lead from
        # the run date with the same pooling as bc, so its members are bc's at leads 1-14
        res["ens"].append(window_totals(bc[:, :ENS_WEEKS * 7], WINDOWS, 1))
        if _W["prov"] is not None:
            excl = int(y) if int(y) in set(bs.CAL_YEARS.tolist()) else None
            pv = np.full_like(raw[:, :PROV_WEEKS * 7], np.nan)
            for L in range(1, PROV_WEEKS * 7 + 1):
                d26 = dt.date(2026, m.month, m.day) + dt.timedelta(days=L - 1)
                for c in range(n_cell):
                    pv[:, L - 1, c] = _prov_transfer(cache, d26, excl, c)(raw[:, L - 1, c])
            res["prov"].append(window_totals(pv, WINDOWS, 1))
        res["obs"].append(obs_windows(_W["all_idx"], _W["all_v"], dt.date(int(y), m.month, m.day), WINDOWS))
        if yi % 5 == 4:
            log(f"reforecast {m}: {yi + 1}/{len(hyears)} years ({time.time() - t0:.0f} s)")
    clim = clim_windows(_W["all_idx"], _W["all_v"], (m.month, m.day), WINDOWS)
    for k in ("raw", "bc", "ens", "prov", "obs"):
        res[k] = np.stack(res[k]) if res[k] else None
    res["clim"] = clim
    return res


def _refc_worker(args):
    base, prov, m = args
    if not _W:
        _refc_init(base, prov)
    return refc_one(m)


def score_hindcast(per_start, configs, masks, windows, n_boot, label):
    """per_start [{date, years, <config> (year, member, window, cell), obs (year, window, cell), clim {year: (window,
    cell)}}] -> {config: {mask: [row per window]}}: units = hindcast years (every start of a year together)."""
    out = {}
    for cfg in configs:
        out[cfg] = {}
        for mk, msel in masks.items():
            rows = []
            for wi, (wname, a, b) in enumerate(windows):
                units, pairs, n_starts = {}, {}, set()
                for st in per_start:
                    F = st.get(cfg)
                    if F is None or wi >= F.shape[2] or not np.isfinite(F[:, :, wi]).any():
                        continue
                    yrs = st["years"]
                    # anomalies of the area-mean: forecast against its own other years, obs against the climatology
                    fm = np.array([np.nanmean(F[i, :, wi][:, msel].mean(axis=0)) for i in range(len(yrs))])
                    for i, y in enumerate(yrs):
                        obs = st["obs"][i, wi][msel]
                        clim = np.stack([v[wi][msel] for yc, v in st["clim"].items() if yc != y])
                        if not np.isfinite(obs).any():
                            continue
                        smp = sample_scores(F[i, :, wi][:, msel], obs, clim)
                        f_an = fm[i] - np.nanmean(np.delete(fm, i))
                        o_an = np.nanmean(obs) - np.nanmean(clim.mean(axis=1))
                        units.setdefault(y, []).append(smp)
                        pairs.setdefault(y, []).append((f_an, o_an))
                        n_starts.add(st["date"])
                if not units:
                    continue
                us = {y: sk.unit_stats(**merge_samples(v), fmean=[p[0] for p in pairs[y]], omean=[p[1] for p in pairs[y]])
                      for y, v in units.items()}
                r = summarize(us, n_boot, {"window": wname, "week": week_no(wname), "lead_days": [a, b],
                                           "n_years": len(us), "n_starts": len(n_starts), "n_cells": int(msel.sum())})
                r["verdict"] = sk.verdict(r["scores"]["rpss"], r["n_years"])
                r["verdict_crpss"] = sk.verdict(r["scores"]["crpss"], r["n_years"])
                r["worse_than_climatology"] = sk.worse_than_climatology(r["scores"]["rpss"])
                rows.append(r)
            out[cfg][mk] = rows
        log(f"{label} {cfg}: scored")
    return out


def part_reforecast(base, workers, prov, n_boot):
    dates = sorted(dt.datetime.strptime(p.stem.split("_")[2], "%Y%m%d").date()
                   for p in (base / "data" / "ecmwf_s2s_reforecast").glob("refc_tp_*_kenya.nc"))
    log(f"reforecast: {len(dates)} model-version dates {dates[0]} .. {dates[-1]}, {workers} worker(s)")
    t0 = time.time()
    jobs = [(base, prov, m) for m in dates]
    if workers > 1:
        import multiprocessing as mp
        with mp.get_context("spawn").Pool(workers, maxtasksperchild=None) as pool:
            per_start = pool.map(_refc_worker, jobs, chunksize=1)
    else:
        per_start = [_refc_worker(j) for j in jobs]
    log(f"reforecast: corrected in {time.time() - t0:.0f} s")
    _, _, lm, masks = load_grid(base)
    cfgs = ["raw", "bc", "ens"] + (["prov"] if prov else [])
    res = score_hindcast(per_start, cfgs, masks, WINDOWS, n_boot, "reforecast")
    hy = per_start[0]["years"]
    return {"dates": [str(d) for d in dates], "years": [hy[0], hy[-1]], "n_years": len(hy), "members": 10,
            "pooling": {str(p["date"]): p["near"] for p in per_start}, "configs": res,
            "seconds": round(time.time() - t0)}


# -- part 2: GEFSv12 reforecasts --------------------------------------------------------------------------------------
def part_gefs(base, gefs_dir, n_boot, min_members=3):
    import blend_subseasonal as bs
    files = sorted(Path(gefs_dir).glob("gefs_refc_*_*.npz"))
    by_init = {}
    for p in files:
        by_init.setdefault(p.stem.split("_")[2], []).append(p)
    by_init = {k: v for k, v in by_init.items() if len(v) >= min_members}
    if not by_init:
        log("gefs: no GEFS reforecasts on disk")
        return None
    n_mem = min(len(v) for v in by_init.values())
    lat, lon, lm, masks = load_grid(base)
    _W.clear()
    _refc_init(base, True)                                               # the provisional mapping's inputs
    windows = [w for w in WINDOWS if w[2] <= 35]
    per_start = []
    t0 = time.time()
    cache = {}
    for tag, ps in sorted(by_init.items()):
        init = dt.datetime.strptime(tag, "%Y%m%d").date()
        mem = []
        for p in sorted(ps)[:n_mem]:
            z = np.load(p)
            da = xr.DataArray(z["precip"], dims=("time", "lat", "lon"), coords={"lat": z["lat"], "lon": z["lon"]})
            mem.append(da.reindex(lat=lat, lon=lon, method="nearest").values[:, lm])      # as Blender.regrid
        raw = np.stack(mem).astype(np.float32)                           # (member, day, cell)
        excl = init.year if init.year in set(bs.CAL_YEARS.tolist()) else None
        pv = np.empty_like(raw)
        for L in range(raw.shape[1]):
            d = init + dt.timedelta(days=L)
            try:
                d26 = dt.date(2026, d.month, d.day)
            except ValueError:
                d26 = dt.date(2026, 2, 28)
            if d26 < dt.date(2026, 10, 1):                               # outside the SEAS5 Oct-start leads
                pv[:, L] = np.nan
                continue
            for c in range(raw.shape[2]):
                pv[:, L, c] = _prov_transfer(cache, d26, excl, c)(raw[:, L, c])
        per_start.append({"date": tag, "years": [init.year], "raw": window_totals(raw, windows, 1)[None],
                          "prov": window_totals(pv, windows, 1)[None],
                          "obs": obs_windows(_W["all_idx"], _W["all_v"], init, windows)[None],
                          "clim": clim_windows(_W["all_idx"], _W["all_v"], (init.month, init.day), windows)})
    log(f"gefs: {len(per_start)} starts x {n_mem} members corrected in {time.time() - t0:.0f} s")
    # a start is one year: units are years, each with its own start date; the anomaly of the area-mean forecast is
    # taken against the other years' forecasts as in the ECMWF part, so join the starts into one block per config
    joined = {"date": "gefs", "years": [s["years"][0] for s in per_start],
              "raw": np.concatenate([s["raw"] for s in per_start]), "prov": np.concatenate([s["prov"] for s in per_start]),
              "obs": np.concatenate([s["obs"] for s in per_start]), "clim": None}
    res = {}
    for cfg in ("raw", "prov"):
        res[cfg] = {}
        for mk, msel in masks.items():
            rows = []
            for wi, (wname, a, b) in enumerate(windows):
                F = joined[cfg][:, :, wi]
                fm = np.array([np.nanmean(F[i][:, msel].mean(axis=0)) for i in range(len(per_start))])
                us = {}
                for i, st in enumerate(per_start):
                    y = st["years"][0]
                    obs = st["obs"][0, wi][msel]
                    clim = np.stack([v[wi][msel] for yc, v in st["clim"].items() if yc != y])
                    if not np.isfinite(obs).any() or not np.isfinite(F[i]).any():
                        continue
                    smp = sample_scores(F[i][:, msel], obs, clim)
                    us[y] = sk.unit_stats(**smp, fmean=[fm[i] - np.nanmean(np.delete(fm, i))],
                                          omean=[np.nanmean(obs) - np.nanmean(clim.mean(axis=1))])
                if not us:
                    continue
                r = summarize(us, n_boot, {"window": wname, "week": week_no(wname), "lead_days": [a, b],
                                           "n_years": len(us), "n_starts": len(us), "n_cells": int(msel.sum())})
                r["verdict"] = sk.verdict(r["scores"]["rpss"], r["n_years"])
                r["verdict_crpss"] = sk.verdict(r["scores"]["crpss"], r["n_years"])
                r["worse_than_climatology"] = sk.worse_than_climatology(r["scores"]["rpss"])
                rows.append(r)
            res[cfg][mk] = rows
    return {"starts": sorted(by_init), "years": [per_start[0]["years"][0], per_start[-1]["years"][0]],
            "n_years": len(per_start), "members": n_mem, "configs": res, "seconds": round(time.time() - t0)}


# -- part 3: real-time runs -------------------------------------------------------------------------------------------
def rt_inputs(base, source, run):
    ymd = f"{run:%Y%m%d}"
    if source in ("s2s-ecmwf", "mr-ecmwf_ens_median"):
        p = base / "data" / "ecmwf_ens" / f"ens_tp_{ymd}00_kenya.nc"
    elif source == "s2s-gefs":
        p = base / "data" / "gefs" / f"gefs_tp_{ymd}_kenya.nc"
    else:
        p = base / "data" / "nwp" / f"nwp_{ymd}.csv"
    return p if p.exists() else None


def part_realtime(base, n_boot, sources=None):
    """Rebuild each run's joined rain (observations to the day before the run) and score every complete window."""
    import pandas as pd
    import blend_subseasonal as bs
    idx = json.loads((base / "backend" / "forecast_runs" / "index.json").read_text(encoding="utf-8"))
    runs = sorted({(r["source"], r["run"]) for r in idx["runs"] if not sources or r["source"] in sources},
                  key=lambda x: (x[1], x[0]))
    lat, lon, lm, masks = load_grid(base)
    hist_idx, hist, all_idx, all_v = load_chirps(base, lat, lon, lm)
    last_obs = max(d for d in all_idx if np.isfinite(all_v[all_idx[d]]).any())
    log(f"realtime: {len(runs)} runs in the index; CHIRPS to {last_obs}")
    b = bs.Blender(base)
    # The parent's members after its observations: the 2026 SEAS5 members with the SEAS5 run's own mapping
    # (Blender.correct). Its saved members (b.seas) hold the observations to its cut-off, so they cannot be used.
    first = min(dt.date.fromisoformat(r) for _, r in runs)
    season_end = dt.date(b.year, 12, 31)
    pdays = [first + dt.timedelta(days=k) for k in range((season_end - first).days + 1)]
    with xr.open_dataset(base / "data" / "seasonal_pr_downloads_ke" / "ecmwf_oct" / f"ecmwf_{b.year}10_d01.nc") as ds:
        tp = ds["tp"].squeeze("forecast_reference_time") if "forecast_reference_time" in ds["tp"].dims else ds["tp"]
        n_lead = (season_end - b.lead0).days + 1
        v = tp.reindex(latitude=b.lat, longitude=b.lon, method="nearest").values[:bs.N_MEMBERS, :n_lead]
    seas26 = np.clip(np.diff(v, axis=1, prepend=0.0), 0, None).astype(np.float32) * 1000.0     # (member, lead, lat, lon)
    b.need(season_end)                                     # the hindcasts once to 31 Dec (need() reloads as leads grow)
    parent = {}
    for d in pdays:                                        # one day's mapping at a time (all of them: ~1 GB)
        parent[d] = b.correct(seas26[:, (d - b.lead0).days], d)[:, lm]
        b.qm.clear()
    del v, seas26
    log(f"realtime: parent SEAS5 members rebuilt for {pdays[0]} .. {pdays[-1]}")
    import onset_rules as orl
    rule = orl.RULES[1]["onset"]
    o_start = dt.date(b.year, 8, 15)
    o_days = [o_start + dt.timedelta(days=k) for k in range((last_obs - o_start).days + 1)]
    o_daily = np.stack([all_v[all_idx[d]] for d in o_days], axis=-1)            # (cell, day) observed
    lookahead = rule["lookahead"]
    o_idx, _ = __import__("agro_onset").detect(o_daily, 0, dry_day_mm=orl.DRY_DAY_MM,
                                                 end_idx=len(o_days) - 1 - lookahead, **rule)
    log(f"realtime: rule-1 onset observed and confirmed (to {o_days[-1 - lookahead]}) in {int(np.isfinite(o_idx).sum())} "
        f"of {len(o_idx)} cells")
    n_season = (season_end - o_start).days + 1

    def onset_days(run, P, info_end):
        """Median member onset (rule 1) of the run and of the parent where the observed onset is on or after the run
        date -> mean absolute error (days), share within 7 days, cells (OND mask)."""
        k0 = (run - o_start).days
        sel = masks["ond"] & np.isfinite(o_idx) & (o_idx >= k0)
        if sel.sum() < 5:
            return None
        n_fc = (dt.date.fromisoformat(info_end) - run).days + 1
        out = {}
        for name in ("forecast", "parent"):
            x = np.full((bs.N_MEMBERS, int(sel.sum()), n_season), np.nan, np.float32)
            x[:, :, :k0] = o_daily[sel, :k0][None]
            for k in range(n_season - k0):
                d = run + dt.timedelta(days=k)
                if name == "forecast" and k < n_fc:
                    x[:, :, k0 + k] = P[:, b.day(d)][:, lm][:, sel]
                else:
                    x[:, :, k0 + k] = parent[d][:, sel]
            idx, _ = __import__("agro_onset").detect(x, 0, dry_day_mm=orl.DRY_DAY_MM, end_idx=n_season - 1, **rule)
            med = np.nanmedian(np.where(np.isfinite(idx), idx, n_season), axis=0)
            err = np.abs(med - o_idx[sel])
            out[name] = {"mae_days": round(float(err.mean()), 1), "within_7d": round(float((err <= 7).mean()), 3)}
        out["cells"] = int(sel.sum())
        return out

    labels = {"mr-ecmwf_ifs025": "ECMWF IFS (HRES)", "mr-gfs_global": "GFS", "mr-gem_global": "GDPS",
              "mr-icon_global": "ICON", "mr-ukmo_global_deterministic_10km": "UKMO Global"}
    clim_cache, csv_cache = {}, {}
    acc = {}                                   # (source, window, mask, ref) -> {unit: [samples]}, pairs
    per_run, skipped, parent_done = [], [], set()
    t0 = time.time()
    for source, run_s in runs:
        run = dt.date.fromisoformat(run_s)
        ok_w = [w for w in RT_WINDOWS if run + dt.timedelta(days=w[2] - 1) <= last_obs]
        p = rt_inputs(base, source, run)
        if not ok_w or p is None:
            skipped.append({"source": source, "run": run_s, "why": "no complete window observed" if not ok_w else
                            "input no longer on disk"})
            continue
        for d in [d for d in b.qm if d < run]:                            # valid days before the run: not needed again
            del b.qm[d]
        b.obs_end = run - dt.timedelta(days=1)                            # every day from the run date is the forecast
        try:
            if source == "s2s-ecmwf":
                P, info = b.ecmwf(str(p))[:2]
                fc_end = (info["ext_days"] or info["ens_days"])[1]        # ENS alone once it reaches 31 Dec
            elif source == "s2s-gefs":
                P, info = b.gefs(str(p))[:2]
                fc_end = info["fc_days"][1]
            elif source == "mr-ecmwf_ens_median":
                P, info = b.ens_only(str(p))[:2]
                fc_end = info["fc_days"][1]
            else:
                if p not in csv_cache:
                    csv_cache.clear()
                    df = pd.read_csv(p)
                    csv_cache[p] = df[df.kind == "grid"]
                rows = csv_cache[p][csv_cache[p].model == source[3:]]
                if rows.empty:
                    skipped.append({"source": source, "run": run_s, "why": "model not in the file"})
                    continue
                P, info = b.nwp(source[3:], run, rows, labels.get(source, source))[:2]
                fc_end = info["fc_days"][1] if info["fc_days"] else str(run - dt.timedelta(days=1))
        except Exception as exc:
            skipped.append({"source": source, "run": run_s, "why": f"{type(exc).__name__}: {str(exc)[:120]}"})
            continue
        # only the forecast's own days: after them the joined members carry the parent's saved members, which hold
        # the observations
        n_fc = (dt.date.fromisoformat(fc_end) - run).days + 1
        ok_w = [w for w in ok_w if w[2] <= n_fc]
        if not ok_w:
            skipped.append({"source": source, "run": run_s, "why": "no complete window within the forecast observed"})
            continue
        i0 = b.day(run)
        n = max(w[2] for w in ok_w)
        fc = P[:, i0:i0 + n][:, :, lm]                                     # (member, day, cell)
        pa = np.stack([parent[run + dt.timedelta(days=k)] for k in range(n)], axis=1)
        Fw, Pw = window_totals(fc, ok_w, 1), window_totals(pa, ok_w, 1)
        Ow = obs_windows(all_idx, all_v, run, ok_w)
        key_c = (run.month, run.day)
        if key_c not in clim_cache:
            clim_cache[key_c] = clim_windows(all_idx, all_v, key_c, RT_WINDOWS, range(1993, 2026))
        names = [w[0] for w in RT_WINDOWS]
        rr = {"source": source, "run": run_s, "windows": {}}
        for wi, (wname, a, bb) in enumerate(ok_w):
            cw = names.index(wname)
            unit = (run + dt.timedelta(days=a - 1)).isocalendar()[:2]        # calendar week the window starts in
            for mk, msel in masks.items():
                clim = np.stack([v[cw][msel] for v in clim_cache[key_c].values()])
                obs = Ow[wi][msel]
                for ref, R in (("clim", None), ("parent", Pw[:, wi][:, msel])):
                    smp = sample_scores(Fw[:, wi][:, msel], obs, clim, ref=R)
                    k = (source, wname, mk, ref)
                    f_an = float(np.nanmean(Fw[:, wi][:, msel])) - float(np.nanmean(clim))
                    o_an = float(np.nanmean(obs)) - float(np.nanmean(clim))
                    acc.setdefault(k, {}).setdefault(unit, []).append((smp, f_an, o_an))
                # the parent alone against climatology (each run date's windows counted once)
                kp = ("parent", wname, mk, "clim")
                if (run, wname, mk) not in parent_done:
                    parent_done.add((run, wname, mk))
                    smp = sample_scores(Pw[:, wi][:, msel], obs, clim)
                    acc.setdefault(kp, {}).setdefault(unit, []).append(
                        (smp, float(np.nanmean(Pw[:, wi][:, msel])) - float(np.nanmean(clim)), float(np.nanmean(obs)) - float(np.nanmean(clim))))
                if mk == "ond":
                    c_f = float(np.nanmean(sk.crps_ensemble(Fw[:, wi][:, msel], obs)))
                    c_p = float(np.nanmean(sk.crps_ensemble(Pw[:, wi][:, msel], obs)))
                    c_c = float(np.nanmean(sk.crps_ensemble(clim, obs)))
                    rr["windows"][wname] = {"crps": round(c_f, 2), "crps_parent": round(c_p, 2), "crps_clim": round(c_c, 2),
                                            "obs_mm": round(float(np.nanmean(obs)), 1),
                                            "fc_mm": round(float(np.nanmean(Fw[:, wi][:, msel])), 1)}
        # onset (Agri rule 1) where it was observed after the run date and confirmed by the observations: the
        # members' median onset with observed rain to the day before the run, then this forecast and SEAS5, against
        # the parent alone (observed rain, then SEAS5)
        od = onset_days(run, P, info_end=fc_end)
        if od is not None:
            rr["onset_rule1"] = od
        per_run.append(rr)
    log(f"realtime: {len(per_run)} runs rebuilt and scored, {len(skipped)} skipped ({time.time() - t0:.0f} s)")
    res = {}
    for (source, wname, mk, ref), units in acc.items():
        us = {u: sk.unit_stats(**merge_samples([x[0] for x in v]), fmean=[x[1] for x in v], omean=[x[2] for x in v])
              for u, v in units.items()}
        n_runs = sum(len(v) for v in units.values())
        r = summarize(us, n_boot, {"window": wname, "n_weeks": len(us), "n_runs": n_runs, "n_seasons": 1})
        r["verdict"] = sk.verdict(r["scores"]["rpss"], 1)               # one season: never more than an indication
        res.setdefault(source, {}).setdefault(ref, {}).setdefault(mk, []).append(r)
    for source in res:
        for ref in res[source]:
            for mk in res[source][ref]:
                res[source][ref][mk].sort(key=lambda r: [w[0] for w in RT_WINDOWS].index(r["window"]))
    # how often each run beats its parent (CRPS over the OND mask), per window
    beats = {}
    for rr in per_run:
        for wname, w in rr["windows"].items():
            e = beats.setdefault(rr["source"], {}).setdefault(wname, [0, 0])
            e[0] += int(w["crps"] < w["crps_parent"])
            e[1] += 1
    onset = {}
    for rr in per_run:
        if "onset_rule1" in rr:
            e = onset.setdefault(rr["source"], {"runs": 0, "cells": 0, "mae_forecast": 0.0, "mae_parent": 0.0,
                                                 "runs_better": 0})
            o = rr["onset_rule1"]
            e["runs"] += 1
            e["cells"] += o["cells"]
            e["mae_forecast"] += o["forecast"]["mae_days"] * o["cells"]
            e["mae_parent"] += o["parent"]["mae_days"] * o["cells"]
            e["runs_better"] += int(o["forecast"]["mae_days"] < o["parent"]["mae_days"])
    for e in onset.values():
        e["mae_forecast"] = round(e["mae_forecast"] / e["cells"], 1)
        e["mae_parent"] = round(e["mae_parent"] / e["cells"], 1)
    return {"last_obs": str(last_obs), "runs": per_run, "skipped": skipped, "scores": res, "onset_rule1": onset,
            "beats_parent": {s: {w: {"runs_better": v[0], "runs": v[1]} for w, v in ws.items()} for s, ws in beats.items()},
            "seconds": round(time.time() - t0)}


# -- part 4: crop hindcast --------------------------------------------------------------------------------------------
def _ranks(x):
    x = np.asarray(x, float)
    o = np.argsort(x, kind="mergesort")
    r = np.empty(len(x))
    xs = x[o]
    i = 0
    while i < len(x):
        j = i
        while j + 1 < len(x) and xs[j + 1] == xs[i]:
            j += 1
        r[o[i:j + 1]] = (i + j) / 2
        i = j + 1
    return r


def spearman(a, b):
    """Rank correlation of a forecast a with the truth b: 0 when the forecast does not vary (it ranks nothing: the
    observations-only reference at sites where every member has the same median yield), NaN when the truth does not."""
    a, b = _ranks(a), _ranks(b)
    if b.std() == 0:
        return np.nan
    if a.std() == 0:
        return 0.0
    return float(np.corrcoef(a, b)[0, 1])


def crop_scores(fc, obs, thr):
    """fc (year, member) yields, obs (year,) -> rank correlation of the median, failure BSS (leave-one-out base
    rate, as crop_engine.hindcast.scores) and failure ROC area."""
    fc, obs = np.asarray(fc, float), np.asarray(obs, float)
    fail = obs < thr
    p = (fc < thr).mean(axis=1)
    base = np.array([np.delete(fail, i).mean() for i in range(len(obs))])
    bs_, bc_ = float(((p - fail) ** 2).mean()), float(((base - fail) ** 2).mean())
    return {"spearman": spearman(np.median(fc, axis=1), obs), "failure_bss": 1 - bs_ / bc_ if bc_ > 0 else np.nan,
            "failure_auc": sk.roc_auc(p, fail)}


def crop_verdict(c, min_years=sk.MIN_YEARS):
    """Per cell: "adds skill" (the forecast's rank correlation or failure BSS beats the observations-only reference:
    lower bound of the paired difference's interval > 0); "skilful, no added skill shown" (the forecast's own rank
    correlation or failure BSS has its lower bound > 0, the difference does not); "no skill shown"; "insufficient
    sample" (fewer than min_years years, or the crop never / always fails and the ranks do not vary)."""
    if c["n_years"] < min_years:
        return "insufficient sample"
    d, f = c["diff"], c["forecast"]
    ok = [k for k in ("spearman", "failure_bss") if f[k]["value"] is not None]
    if not ok:
        return "insufficient sample"
    if any(d[k]["lo"] is not None and d[k]["lo"] > 0 for k in ok):
        return "adds skill"
    if any(f[k]["lo"] is not None and f[k]["lo"] > 0 for k in ok):
        return "skilful, no added skill shown"
    return "no skill shown"


def part_crop(base, n_boot, thresholds=None):
    p = base / "outputs" / "crop_engine" / "verification" / "hindcast_s2s.json"
    if not p.exists():
        log("crop: no hindcast_s2s.json")
        return None
    d = json.loads(p.read_text(encoding="utf-8"))
    if thresholds is None:
        import yaml
        v = yaml.safe_load((REPO / "crop_engine" / "varieties.yaml").read_text(encoding="utf-8"))
        v = v.get("varieties", v)
        thresholds = {k: float(x["failure_t_ha"]) for k, x in v.items() if isinstance(x, dict) and "failure_t_ha" in x}
    rng = np.random.default_rng(0)
    out = {}
    a = (1 - sk.CI_LEVEL) / 2
    for sid, vs in d["members"].items():
        for vk, inits in vs.items():
            thr = thresholds[vk]
            for md, kinds in inits.items():
                cell = d["sites"][sid][vk][md]
                yy = [str(y) for y in cell["years"]]
                obs = np.array(cell["observed_t_ha"], float)
                fcs = {}
                for kind in ("forecast", "forecast_t", "reference"):
                    if kind in kinds:
                        rows = [kinds[kind][y] for y in yy]
                        n = min(map(len, rows))
                        fcs[kind] = np.array([r[:n] for r in rows], float)
                Y = len(obs)
                draws = rng.integers(0, Y, size=(n_boot, Y))
                res = {"n_years": Y, "years": [int(yy[0]), int(yy[-1])], "failure_rate": round(float((obs < thr).mean()), 3)}
                boot = {k: {s: [] for s in ("spearman", "failure_bss", "failure_auc")} for k in fcs}
                for dr in draws:
                    for k, f in fcs.items():
                        for s, v in crop_scores(f[dr], obs[dr], thr).items():
                            boot[k][s].append(v)
                for k, f in fcs.items():
                    val = crop_scores(f, obs, thr)
                    res[k] = {}
                    for s, v in val.items():
                        bb = np.asarray(boot[k][s], float)
                        bb = bb[np.isfinite(bb)]
                        ok = np.isfinite(v) and len(bb) > n_boot / 2
                        res[k][s] = {"value": round(float(v), 3) if np.isfinite(v) else None,
                                     "lo": round(float(np.quantile(bb, a)), 3) if ok else None,
                                     "hi": round(float(np.quantile(bb, 1 - a)), 3) if ok else None}
                res["diff"] = {}
                for s in ("spearman", "failure_bss", "failure_auc"):
                    fv, rv = res["forecast"][s]["value"], res["reference"][s]["value"]
                    dd = np.asarray(boot["forecast"][s], float) - np.asarray(boot["reference"][s], float)
                    dd = dd[np.isfinite(dd)]
                    ok = fv is not None and rv is not None and len(dd) > n_boot / 2
                    res["diff"][s] = {"value": round(fv - rv, 3) if ok else None,
                                      "lo": round(float(np.quantile(dd, a)), 3) if ok else None,
                                      "hi": round(float(np.quantile(dd, 1 - a)), 3) if ok else None}
                res["verdict"] = crop_verdict(res)
                out.setdefault(sid, {}).setdefault(vk, {})[md] = res
    return {"source": str(p.relative_to(base)), "created": d.get("created"), "config_hash": d.get("config_hash"),
            "inits": d.get("inits"), "rule": d.get("rule"), "cells": out}


# -- verdicts for the dashboard ---------------------------------------------------------------------------------------
def _weeks_text(weeks):
    """[1, 2, 3] -> "weeks 1-3"; [3] -> "week 3"; [1, 3] -> "weeks 1 and 3"."""
    weeks = sorted(weeks)
    if not weeks:
        return ""
    if len(weeks) == 1:
        return f"week {weeks[0]}"
    if weeks == list(range(weeks[0], weeks[-1] + 1)):
        return f"weeks {weeks[0]}-{weeks[-1]}"
    return "weeks " + ", ".join(map(str, weeks[:-1])) + f" and {weeks[-1]}"


def _status(good, weeks, proxy=False):
    """verified: skill shown at every lead week the source forecasts (weeks); partly verified: at some of them;
    experimental: at none. " (proxy)" when skill shown at a week rests on another configuration of the same model
    (ECMWF ENS judged on the extended-range reforecasts)."""
    if not good:
        return "experimental"
    st = "verified" if set(weeks) <= set(good) else "partly verified"
    return st + " (proxy)" if proxy else st


def _ecmwf_verdict(ens_good, ens_corr, ext_good, ext_corr, n_weeks, yrs):
    """s2s-ecmwf's status, weeks and label from the skilful weeks of its ENS part (weeks 1-ENS_WEEKS, corrected with
    ens_corr) and of its extended-range part (the later weeks, ext_corr)."""
    good = [w for w in range(1, n_weeks + 1) if (w in ens_good if w <= ENS_WEEKS else w in ext_good)]
    not_shown = [w for w in range(1, n_weeks + 1) if w not in good]
    proxy = any(w <= ENS_WEEKS for w in good)
    parts = []
    if good:
        parts.append(f"Rain skill shown in past seasons for {_weeks_text(good)} (ECMWF reforecasts {yrs[0]}-{yrs[1]}, "
                     "Short Rains area" + ("; ENS weeks 1-2 judged on the extended-range reforecasts" if proxy else "") + ")")
    ens_ns = [w for w in not_shown if w <= ENS_WEEKS]
    ext_ns = [w for w in not_shown if w > ENS_WEEKS]
    if ens_ns:
        parts.append(f"not for {_weeks_text(ens_ns)} (ECMWF ENS with its {ens_corr} bias correction)")
    if ext_ns:
        parts.append(f"not for {_weeks_text(ext_ns)}" + (" (extended range with the provisional bias correction: not "
                                                         "tested)" if ext_corr == "provisional" else ""))
    if not good:
        label = ("No rain skill shown in past seasons at any lead week: experimental." if "provisional" not in (ens_corr, ext_corr)
                 else "No rain skill shown in past seasons with this run's bias correction (provisional: no ECMWF "
                      "reforecasts near its date): experimental.")
    else:
        label = "; ".join(parts) + (": experimental there." if not_shown else ".")
    return {"status": _status(good, range(1, n_weeks + 1), proxy), "skill_weeks": good, "label": label}


def _ens_verdict(good, corr, yrs):
    """mr-ecmwf_ens_median (ENS days 1-15 only) from the skilful ENS weeks with the correction corr."""
    ens_weeks = list(range(1, ENS_WEEKS + 1))
    if good:
        rest = sorted(set(ens_weeks) - set(good))
        label = (f"Rain skill shown in past seasons for {_weeks_text(good)} (ECMWF extended-range reforecasts "
                 f"{yrs[0]}-{yrs[1]} with the {corr} bias correction, standing in for ENS: the same model, ENS itself "
                 "not hindcast; Short Rains area)" + (f"; not for {_weeks_text(rest)}: experimental there." if rest else "."))
    else:
        label = (f"No rain skill shown in past seasons with its {corr} bias correction (tested on ECMWF's extended-range "
                 "reforecasts, the same model): experimental.")
    return {"status": _status(good, ens_weeks, proxy=True), "skill_weeks": good, "label": label}


def source_verdicts(res):
    """Per forecast-run source: status, the lead weeks of rain with skill shown ("skill_weeks", the configuration the
    source uses in each week), a one-line label (ASCII, shown on the dashboard), the evidence."""
    out = {}
    ref = (res.get("reforecast") or {}).get("configs", {})
    gefs = (res.get("gefs") or {}).get("configs", {})

    def weeks(cfg_rows):
        return sk.skilful_leads([r for r in cfg_rows if r["week"] is not None])

    bc_good, _ = weeks(ref["bc"]["ond"]) if ref.get("bc") else ([], 0)
    pv_good, _ = weeks(ref["prov"]["ond"]) if ref.get("prov") else ([], 0)
    # ENS days 1-15: the reforecast mapping ("ens", since Dec 2026); results made before it have only "prov"
    has_ens = bool(ref.get("ens"))
    ens_good = [w for w in (weeks(ref["ens"]["ond"])[0] if has_ens else pv_good) if w <= ENS_WEEKS]
    pv_good_ens = [w for w in pv_good if w <= ENS_WEEKS]
    yrs = res.get("reforecast", {}).get("years")
    ev_ecmwf = (f"ECMWF extended-range reforecasts {yrs[0]}-{yrs[1]} ({res['reforecast']['n_years']} years, "
                f"{len(res['reforecast']['dates'])} start dates), leave-one-year-out bias correction; weeks 1-2 stand in "
                "for ECMWF ENS (same model, ENS not hindcast)") if yrs else None
    if ref:
        n_bc = max([r["week"] for r in ref["bc"]["ond"] if r["week"] is not None] or [0])
        ens_ref = "reforecast" if has_ens else "provisional"
        # s2s-ecmwf: weeks 1-2 are ENS, weeks 3-6 the extended range ("bc"); each week is judged in the configuration
        # the run uses there. "variants": the verdict of runs whose days fell back to the provisional mapping (no
        # reforecast model-version date near the run date; ENS before Dec 2026), picked per run by
        # s2s_skill.run_verification from the run's bias_correction
        e_ens = {"reforecast": ens_good, "provisional": pv_good_ens}
        e_ext = {"reforecast": bc_good, "provisional": []}     # the extended range is not tested with the provisional mapping
        out["s2s-ecmwf"] = {
            **_ecmwf_verdict(e_ens[ens_ref], ens_ref, e_ext["reforecast"], "reforecast", n_bc, yrs),
            "skilful_weeks_bc": bc_good, "skilful_weeks_ens": ens_good, "skilful_weeks_provisional": pv_good,
            "ens_correction": ens_ref, "evidence": ev_ecmwf,
            "variants": {k: _ecmwf_verdict(e_ens[a], a, e_ext[b], b, n_bc, yrs)
                         for k, a, b in (("ens_provisional", "provisional", "reforecast"),
                                         ("ext_provisional", ens_ref, "provisional"),
                                         ("provisional", "provisional", "provisional"))}}
        out["mr-ecmwf_ens_median"] = {
            **_ens_verdict(e_ens[ens_ref], ens_ref, yrs), "ens_correction": ens_ref, "evidence": ev_ecmwf,
            "variants": {"provisional": _ens_verdict(pv_good_ens, "provisional", yrs)}}
    if gefs:
        g_good, _ = weeks(gefs["prov"]["ond"])
        gy, gn, gm = res["gefs"]["years"], res["gefs"]["n_years"], res["gefs"]["members"]
        g_weeks = [r["week"] for r in gefs["prov"]["ond"] if r["week"] is not None]
        out["s2s-gefs"] = {
            "status": _status(g_good, g_weeks), "skill_weeks": g_good,
            "label": (f"Rain skill shown in past seasons for {_weeks_text(g_good)} (GEFSv12 reforecasts {gy[0]}-{gy[1]}, "
                      f"{gn} starts, {gm} members, Short Rains area); experimental beyond." if g_good else
                      f"No rain skill shown in GEFSv12 reforecasts {gy[0]}-{gy[1]} ({gn} starts near 1 Nov, {gm} members) "
                      "with its provisional bias correction: experimental."),
            "evidence": f"GEFSv12 reforecasts, {gn} starts near 1 Nov, {gm} members, leave-one-year-out provisional "
                        "correction"}
    else:
        out["s2s-gefs"] = {"status": "experimental", "skill_weeks": [],
                           "label": "Not tested on past seasons (no GEFS reforecasts used): experimental.",
                           "evidence": None}
    for s in ("mr-ecmwf_ifs025", "mr-gfs_global", "mr-gem_global", "mr-icon_global", "mr-ukmo_global_deterministic_10km"):
        out[s] = {"status": "experimental", "skill_weeks": [],
                  "label": "Deterministic model with no reforecasts: checked against this season's rain only (one season); "
                           "experimental.", "evidence": None}
    rt = (res.get("realtime") or {}).get("scores", {})
    for s, v in out.items():
        rows = (rt.get(s) or {}).get("clim", {}).get("ond", [])
        if rows:
            v["realtime"] = {r["window"]: {"crpss": r["scores"]["crpss"]["value"], "rpss": r["scores"]["rpss"]["value"],
                                           "runs": r["n_runs"]} for r in rows}
        par = (rt.get(s) or {}).get("parent", {}).get("ond", [])
        if par:
            v["realtime_vs_parent"] = {r["window"]: r["scores"]["crpss"]["value"] for r in par}
    return out


def crop_verdicts(res):
    c = (res.get("crop") or {}).get("cells")
    if not c:
        return None
    return {sid: {vk: {md: x["verdict"] for md, x in ms.items()} for vk, ms in vs.items()} for sid, vs in c.items()}


def write_summary(res, path):
    s = {"doc": DOC, "created": res.get("created"), "rules": sk.VERDICT_RULES,
         "sources": source_verdicts(res),
         "crop": {"s2s-ecmwf": crop_verdicts(res), "inits": (res.get("crop") or {}).get("inits"),
                  "years": [2006, 2025] if res.get("crop") else None,
                  "label": "Crop hindcast with ECMWF reforecasts (AquaCrop, rule 1, 2006-2025): does the 46-day rain "
                           "improve on the observations alone?"} if res.get("crop") else None}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(s, indent=1, ensure_ascii=True) + "\n", encoding="utf-8")
    log(f"summary -> {path}")
    return s


def _ci(x, k=2):
    if not x or x.get("value") is None:
        return "-"
    lo, hi = x.get("lo"), x.get("hi")
    f = f"{{:.{k}f}}"
    return f.format(x["value"]) + (f" ({f.format(lo)} to {f.format(hi)})" if lo is not None else "")


def tables(res):
    """Markdown tables of the results (for S2S_VALIDATION.md)."""
    L = []
    hdr = "| Lead | Verdict | RPSS | CRPSS | ROC below | ROC above | Corr. area mean | Rel. slope above | n |"
    sep = "|---|---|---|---|---|---|---|---|---|"

    def rows(rr, nkey):
        for r in rr:
            sc = r["scores"]
            L.append(f"| {r['window']} | {r['verdict']} | {_ci(sc['rpss'])} | {_ci(sc['crpss'])} | {_ci(sc['roc_bn'])} | "
                     f"{_ci(sc['roc_an'])} | {_ci(sc['corr'])} | {r['reliability_an']['slope']} | {r[nkey]} / {r['n_samples']} |")
    for part, title in (("reforecast", "ECMWF extended-range reforecasts"), ("gefs", "GEFSv12 reforecasts")):
        R = res.get(part)
        if not R:
            continue
        for cfg, rr in R["configs"].items():
            for mk, x in rr.items():
                L += ["", f"### {title}: {cfg}, {mk} mask", "", hdr, sep]
                rows(x, "n_years")
    rt = (res.get("realtime") or {}).get("scores", {})
    if rt:
        L += ["", "### Real time 2026 (OND mask): CRPSS against climatology / against the parent SEAS5 run, RPSS", "",
              "| Source | Window | Runs | Weeks | CRPSS vs clim | RPSS vs clim | CRPSS vs parent | ROC above |", "|---|---|---|---|---|---|---|---|"]
        for s_, refs in sorted(rt.items()):
            par = {r["window"]: r for r in refs.get("parent", {}).get("ond", [])}
            for r in refs.get("clim", {}).get("ond", []):
                pr = par.get(r["window"])
                L.append(f"| {s_} | {r['window']} | {r['n_runs']} | {r['n_weeks']} | {_ci(r['scores']['crpss'])} | "
                         f"{_ci(r['scores']['rpss'])} | {_ci(pr['scores']['crpss']) if pr else '-'} | {_ci(r['scores']['roc_an'])} |")
    c = (res.get("crop") or {}).get("cells")
    if c:
        L += ["", "### Crop hindcast (AquaCrop, rule 1): rank correlation and failure BSS, forecast / difference to observations only", "",
              "| Site | Crop | Start | Verdict | r forecast | r difference | Failure BSS forecast | BSS difference |", "|---|---|---|---|---|---|---|---|"]
        for sid, vs in c.items():
            for vk, ms in vs.items():
                for md, x in ms.items():
                    L.append(f"| {sid} | {vk} | {md} | {x['verdict']} | {_ci(x['forecast']['spearman'])} | {_ci(x['diff']['spearman'])} | "
                             f"{_ci(x['forecast']['failure_bss'])} | {_ci(x['diff']['failure_bss'])} |")
    return chr(10).join(L) + chr(10)


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, tuple):
        return list(o)
    raise TypeError(type(o))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", type=Path, default=REPO, help="repository holding data/, outputs/ and backend/forecast_runs")
    ap.add_argument("--parts", nargs="+", default=["reforecast", "gefs", "realtime", "crop"],
                    choices=["reforecast", "gefs", "realtime", "crop", "summary"])
    ap.add_argument("--out", type=Path, default=REPO / "outputs" / "verification" / "s2s_validation.json")
    ap.add_argument("--summary", type=Path, default=None, help=f"also write the dashboard's verdicts here (e.g. {SUMMARY})")
    ap.add_argument("--gefs-dir", type=Path, default=REPO / "outputs" / "gefs_reforecast")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--no-prov", action="store_true", help="skip the provisional-mapping configuration (weeks 1-2)")
    ap.add_argument("--n-boot", type=int, default=1000)
    ap.add_argument("--sources", nargs="+", help="real time: only these sources")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import os
    os.environ.setdefault("PIPELINE_BASE", str(a.base))
    res = json.loads(a.out.read_text(encoding="utf-8")) if a.out.exists() else {}
    t0 = time.time()
    for part in a.parts:
        t = time.time()
        if part == "reforecast":
            res["reforecast"] = part_reforecast(a.base, a.workers, not a.no_prov, a.n_boot)
        elif part == "gefs":
            g = part_gefs(a.base, a.gefs_dir, a.n_boot)
            if g:
                res["gefs"] = g
        elif part == "realtime":
            res["realtime"] = part_realtime(a.base, a.n_boot, a.sources)
        elif part == "crop":
            c = part_crop(a.base, a.n_boot)
            if c:
                res["crop"] = c
        if part != "summary":
            res.setdefault("timing_s", {})[part] = round(time.time() - t)
            log(f"{part}: {time.time() - t:.0f} s")
    res["created"] = dt.datetime.now().astimezone().isoformat(timespec="minutes")
    res["rules"] = sk.VERDICT_RULES
    res["verdicts"] = source_verdicts(res) if (res.get("reforecast") or res.get("realtime")) else {}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(res, default=_json_default, indent=1), encoding="utf-8")
    log(f"wrote {a.out} ({time.time() - t0:.0f} s)")
    (a.out.parent / (a.out.stem + "_tables.md")).write_text(tables(res), encoding="utf-8")
    if a.summary:
        write_summary(res, a.summary)


if __name__ == "__main__":
    main()

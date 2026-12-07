"""
The simulation jobs of a regional project (kind regional.simulate): one engine on a chunk of cells, for one year of a
mode (normal: every year of the chunk in one job), from the weather prepare.py stored. The tasks are those of
grid.benchmark / grid.dssat_benchmark (normal), crop_engine.hindcast.simulate (hindcast) and grid.seasonal_run
(outlook), built from the stored arrays; the engine runs them one after another (the queue's workers are the
parallelism).

Output: <out>/parts/<mode>/<engine>/<year>/<chunk>.json  {cell: {variety: {rule: [outcome per member]}}}, the
outcomes cut to the keys the aggregation reads (KEEP).
"""
import datetime as dt
import json
import os
import pickle
import time
from pathlib import Path

import numpy as np
import pandas as pd

KEEP = ("status", "planting", "harvest", "yield_t_ha", "potential_t_ha", "stress_days", "rain_mm", "sowings",
        "first_planting", "biomass_t_ha", "irrigation_mm", "et_mm", "transpiration_mm", "evaporation_mm", "runoff_mm",
        "drainage_mm", "capillary_rise_mm", "water_productivity_kg_m3", "rain_lost_pct", "heat_days_flowering",
        "cold_days_flowering")


class NotReady(RuntimeError):
    """The weather is not prepared yet: the job fails and is retried after its backoff."""


def part_path(out, mode, engine, year, chunk):
    return Path(out) / "parts" / mode / engine.replace(":", "_").replace(".", "_") / str(year) / f"{chunk:03d}.json"


def _date(s):
    return dt.date.fromisoformat(str(s)) if s else None


def _dssat_runs(p):
    """DSSAT's run folders under the project's out folder unless CROP_ENGINE_DSSAT_RUNS says otherwise: a job run by
    any worker never uses the daily update's (data/crop_engine/dssat/run)."""
    import sys
    runs = os.environ.setdefault("CROP_ENGINE_DSSAT_RUNS", str(Path(p.out) / "dssat_runs"))
    dsa = sys.modules.get("crop_engine.adapters.dssat_adapter")
    if dsa is not None:                                                  # imported already: its folder is fixed at import
        dsa.RUNS = Path(runs)


def operational(p, engine):
    """Whether prepare found grid.py's own normal usable for this engine (prepare.operational_normal)."""
    f = Path(p.out) / "operational_normal.json"
    return f.exists() and json.loads(f.read_text(encoding="utf-8")).get(engine, {}).get("usable", False)


def varieties_for(p, engine):
    """{key: variety} the engine grows of the project's varieties (with its crop parameters)."""
    from crop_engine import run_outlook as ro
    _, vs = ro.load_varieties(p.varieties)
    use = engine.varieties(vs)
    return {vk: vs[vk] for vk in use}


def tasks(p, mode, year, engine, ids, varieties):
    """The engine's tasks of the cells `ids` for one year of `mode` (outlook: year "run") → (tasks, keys)."""
    from crop_engine.scenarios import planting as pl
    soils = pickle.loads((p.out / "soils.pkl").read_bytes())
    kept = json.loads((p.out / "cells.json").read_text(encoding="utf-8"))
    cells = [c["id"] for c in kept]
    lat_lon = {c["id"]: (c["cell_lat"], c["cell_lon"]) for c in kept}
    w = np.load(p.out / "weather" / mode / f"{year}.npz")
    dates = pd.DatetimeIndex(w["dates"])
    out, keys = [], []
    met = engine.needs_met
    if met and "rad" not in w.files:
        raise RuntimeError(f"no radiation, humidity or wind in the stored {mode} weather of {year}")
    for cid in ids:
        if cid not in lat_lon:                                           # left out by prepare (no weather or soil)
            continue
        k = cells.index(cid)
        rain = w["rain"][:, k]                                           # (member, T)
        resow = pl.sowing_opportunities(rain, dates)
        for rk in p.rules:
            if mode == "normal":
                plant = [_date(w[f"plant_{rk}"][k])]
            elif mode == "hindcast":
                plant = [pl.doy_to_date(v, int(year)) for v in w[f"onset_{rk}"][:, k]]
            else:
                plant = [_date(x) for x in w[f"plantm_{rk}"][k]]
            for vk, v in varieties.items():
                t = dict(dates=dates.values, rain=rain, tmax=w["tmax"][:, k], tmin=w["tmin"][:, k], et0=w["et0"][:, k],
                         source=w["source"], planting=plant, resow=resow, variety=v, kw=v["kw"], layers=soils[cid],
                         initial_frac=float(w["frac"][k]))
                if met:
                    la, lo = lat_lon[cid]
                    t.update(rad=w["rad"][:, k], vap=w["vap"][:, k], wind2=w["wind2"][:, k], lat=la, lon=lo,
                             elev=float(w["elev"][k]))
                    if mode == "normal":
                        t.update(engine.met_extra)
                t.update(engine.extra)
                out.append(t)
                keys.append((cid, vk, rk))
    return out, keys


def simulate(project, mode, engine, years, chunk, cells, out=None, overrides=None):
    """Job function (kind regional.simulate): the engine on the cells of one chunk for the years (or ["run"]) of
    `mode` → {"path", "seasons", "seconds"} (one part file per year). Parts already written are kept."""
    from crop_engine.regional import engines as E
    from crop_engine.regional import spec as S
    p = S.load(project, {**(overrides or {}), **({"out": out} if out else {})})
    _dssat_runs(p)
    eng = E.get(engine)
    fn = eng.function()
    wdir = p.out / "weather" / mode
    stamp = wdir / "config.json"
    if not stamp.exists() or json.loads(stamp.read_text())["digest"] != p.digest() or             any(not (wdir / f"{y}.npz").exists() for y in years):
        raise NotReady(f"the {mode} weather of {p.name} is not prepared yet ({wdir}): the prepare job runs first")
    varieties = varieties_for(p, eng)
    if mode == "normal" and operational(p, engine):
        return {"paths": [], "seasons": 0, "seconds": 0.0, "reused": "grid.py's normal (operational_normal.json)"}
    t0, n, paths = time.time(), 0, []
    run = json.loads((wdir / "run.json").read_text(encoding="utf-8")) if mode == "outlook" else {}
    for y in years:
        path = part_path(p.out, mode, engine, y, chunk)
        paths.append(str(path))
        if path.exists():
            old = json.loads(path.read_text(encoding="utf-8"))
            if old.get("digest") == p.digest() and old.get("obs_end") == run.get("obs_end"):   # the outlook: same day's
                continue
        ts, keys = tasks(p, mode, y, eng, cells, varieties)
        res = {}
        for t, (cid, vk, rk) in zip(ts, keys):
            try:
                members = fn(t)
            except Exception as exc:                                     # a model error: an outcome, not a lost job
                members = [{"status": "error", "error": f"{type(exc).__name__}: {str(exc)[:200]}"}] * len(t["planting"])
            res.setdefault(cid, {}).setdefault(vk, {})[rk] = [{k: m.get(k) for k in KEEP if k in m}
                                                              for m in members]
            n += len(members)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        tmp.write_text(json.dumps({"digest": p.digest(), "mode": mode, "engine": engine, "year": y,
                                   "obs_end": run.get("obs_end"), "cells": res}), encoding="utf-8")
        os.replace(tmp, path)
    return {"paths": paths, "seasons": n, "seconds": round(time.time() - t0, 1)}

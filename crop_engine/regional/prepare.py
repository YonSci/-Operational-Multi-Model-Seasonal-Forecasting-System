"""
The weather of a project's cells, made once per mode and stored for the simulation jobs (a job then needs only numpy
and its engine: about 0.2 GB, where the inputs take 1.3 GB and 1.5 min for 97 cells).

  <out>/cells.json                 the cells kept (grid.crop_cells, then grid.inputs: on the forecast's land grid,
                                   with soil, and with ERA5-Land radiation where an engine needs it) and their weights
  <out>/soils.pkl                  {cell: SoilGrids layers} (grid.inputs)
  <out>/weather/<mode>/<year>.npz  rain, tmax, tmin, et0 (member, cell, T), the dates, the 1 Aug soil water (cell,),
                                   the sowing dates (normal: one per cell and rule; hindcast: each member's onset
                                   day), and with needs_met rad, vap, wind2 (member, cell, T) and elev (cell,)

normal    each year's observed weather (weather.Inputs.observed), sown as grid.benchmark / run_outlook.benchmark:
          the FAO onset of the historical FAO water balance, an Agri rule's onset in the observed rain
hindcast  each year's 1 Oct SEAS5 forecast (crop_engine.hindcast.season: observed to 30 Sep, then the members), sown
          at each member's onset of that forecast (crop_engine.hindcast.ONSETS)
outlook   the current seasonal run (SEAS5 1 Oct + the latest observations), built as grid.seasonal_run builds it
"""
import datetime as dt
import json
import os
import pickle
import time
from pathlib import Path

import numpy as np


def log(m):
    print(f"[{dt.datetime.now():%H:%M:%S}] regional: {m}", flush=True)


def _atomic_npz(path, **arrays):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.stem + ".part.npz")
    np.savez_compressed(tmp, **arrays)
    os.replace(tmp, path)


def _atomic_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _dates_iso(dates):
    return np.array([str(d.date()) for d in dates])


def _plant_str(d):
    return "" if d is None else str(d)


def cells_and_inputs(p):
    """(inputs, soils, cells) of the project p: grid.crop_cells, then grid.inputs (no temperature top-up: the files
    on disk)."""
    from crop_engine import grid as G
    from crop_engine.regional import engines as E
    cells = G.crop_cells(p.units, p.min_ha, crop=p.mapspam_crop)
    need_met = any(E.get(e).needs_met for e in p.engines)
    log(f"{p.name}: {len(cells)} cells with at least {p.min_ha:.0f} ha ({cells.area_ha.sum():.0f} ha)")
    inp, soils, cells = G.inputs(cells, refresh=False, with_met=need_met)
    if need_met and inp.met2 is None:
        raise RuntimeError(f"no ERA5-Land radiation, humidity and wind for the cells: {inp.met2_note}")
    return inp, soils, cells


def prepare(project, modes, years=None, out=None, overrides=None):
    """Job function (kind regional.prepare): the weather of the project's cells for each mode of `modes` ("normal",
    "hindcast", "outlook"), one set of inputs for all; years: {mode: [years]} (default the project's) → {mode: years
    made}. Years already on disk for this configuration are kept (the outlook is always made again)."""
    from crop_engine.regional import spec as S
    p = S.load(project, {**(overrides or {}), **({"out": out} if out else {})})
    t0 = time.time()
    modes = [modes] if isinstance(modes, str) else list(modes)
    todo = {}
    for mode in modes:
        ys = list((years or {}).get(mode) or p.years(mode)) if mode != "outlook" else ["run"]
        wdir = p.out / "weather" / mode
        stamp = wdir / "config.json"
        have = json.loads(stamp.read_text()) if stamp.exists() else None
        todo[mode] = [y for y in ys if have != {"digest": p.digest(), "mode": mode} or not (wdir / f"{y}.npz").exists()
                      or mode == "outlook"]
    if not any(todo.values()) and (p.out / "cells.json").exists():
        log(f"{p.name}: weather of {', '.join(modes)} already prepared")
        return {m: [] for m in modes}
    inp, soils, cells = cells_and_inputs(p)
    _atomic_text(p.out / "cells.json", json.dumps([
        {"id": r.id, "cell_lat": r.cell_lat, "cell_lon": r.cell_lon, "area_ha": r.area_ha, "weights": r.weights}
        for r in cells.itertuples()]))
    with open(p.out / "soils.pkl.part", "wb") as f:
        pickle.dump(soils, f)
    os.replace(p.out / "soils.pkl.part", p.out / "soils.pkl")
    met = any(_engine(e).needs_met for e in p.engines)
    if "normal" in modes:
        _atomic_text(p.out / "operational_normal.json",
                     json.dumps(operational_normal(p, inp, (years or {}).get("normal") or p.years("normal"))))
    for mode, ys in todo.items():
        if not ys:
            continue
        wdir = p.out / "weather" / mode
        stamp = wdir / "config.json"
        if stamp.exists() and json.loads(stamp.read_text()) != {"digest": p.digest(), "mode": mode}:
            for f in wdir.glob("*.npz"):                                 # another configuration's weather
                f.unlink()
            stamp.unlink()
        t1 = time.time()
        if mode == "normal":
            _normal(inp, p, ys, wdir, met)
        elif mode == "hindcast":
            _hindcast(inp, p, ys, wdir, met)
        else:
            _outlook(inp, p, wdir, met)
        _atomic_text(wdir / "config.json", json.dumps({"digest": p.digest(), "mode": mode}))
        log(f"{p.name} {mode}: weather of {len(ys)} year(s) at {len(inp.sites)} cells in {time.time() - t1:.0f} s")
    log(f"{p.name}: prepared in {time.time() - t0:.0f} s")
    return {m: ys for m, ys in todo.items()}


def _engine(name):
    from crop_engine.regional import engines as E
    return E.get(name)


def _normal(inp, p, years, wdir, met):
    import onset_rules as orl  # noqa: E402  (scripts/, on sys.path via config)
    from crop_engine.scenarios import planting as pl
    pet = orl.load_pet(inp.lat, inp.lon, orl.EXT_DAYS)
    fao = pl.observed_fao_dates(inp.sites, years)
    for y in years:
        ds = inp.observed(y)
        dates = ds.time.to_index()
        rain = ds.precip_mm.values
        plant = {}
        for rk in p.rules:
            plant[rk] = np.array([_plant_str(pl.observed_rule_date(rain[0, k], dates, pet[:, s.i, s.j], rk)
                                             if rk.startswith("rule") else fao[s.id].get(y))
                                  for k, s in enumerate(inp.sites)])
        arrays = dict(rain=rain, tmax=ds.tmax_c.values, tmin=ds.tmin_c.values, et0=ds.et0_mm.values,
                      source=ds.precip_source.values, dates=_dates_iso(dates), frac=inp.initial_water(y).astype(float),
                      **{f"plant_{rk}": v for rk, v in plant.items()})
        if met:
            if "rad_mj_m2" not in ds:
                raise RuntimeError(f"no radiation, humidity or wind in the {y} weather ({ds.attrs.get('radiation')})")
            arrays.update(rad=ds.rad_mj_m2.values, vap=ds.vap_hpa.values, wind2=ds.wind2_ms.values,
                          elev=ds.elev_m.values)
        _atomic_npz(wdir / f"{y}.npz", **arrays)


def _hindcast(inp, p, years, wdir, met):
    from crop_engine import config as C
    from crop_engine import hindcast as H
    for y in years:
        m = {} if met else None
        rain, tmax, tmin, et0, dates = H.season(inp, y, p.hindcast_temperature, m)
        arrays = dict(rain=rain, tmax=tmax, tmin=tmin, et0=et0,
                      source=np.full(len(dates), C.PRECIP_SOURCES.index("seasonal"), np.int8),
                      dates=_dates_iso(dates), frac=inp.initial_water(y).astype(float))
        for rk in p.rules:
            arrays[f"onset_{rk}"] = H._grid(H.ONSETS[rk], y, inp.ii, inp.jj).astype(np.float32)      # (member, cell)
        if met:
            arrays.update(rad=m["rad_mj_m2"], vap=m["vap_hpa"], wind2=m["wind2_ms"], elev=np.asarray(m["elev"]))
        _atomic_npz(wdir / f"{y}.npz", **arrays)


def _outlook(inp, p, wdir, met):
    """The seasonal run's members at the cells, as grid.seasonal_run makes them (its weather and sowing dates)."""
    import forecast_runs as fr  # noqa: E402
    from crop_engine.data import weather as W
    from crop_engine.scenarios import planting as pl
    b = inp.b
    P = b.seas
    segs = [{"kind": "obs", "label": "Observed rainfall (CHIRPS)", "start": f"{b.win0}", "end": f"{b.obs_end}"},
            {"kind": "seas", "label": "ECMWF SEAS5 seasonal forecast", "start": f"{b.obs_end + dt.timedelta(days=1)}",
             "end": f"{b.last}"}]
    attrs = {"forecast_source": "seasonal", "model_label": "ECMWF SEAS5 (Oct 01 + latest obs)", "run_date": f"{b.lead0}",
             "obs_end": f"{b.obs_end}", "members_kind": "ensemble (SEAS5)", "segments": segs}
    ds = inp.forecast(P, segs, attrs)
    problems = W.validate(ds)
    if problems:
        raise ValueError(f"outlook: weather inputs invalid: {'; '.join(problems)}")
    meth_res = fr.Methods(inp.year).run(P, np.zeros(P.shape[1], bool))
    arrays = dict(rain=ds.precip_mm.values, tmax=ds.tmax_c.values, tmin=ds.tmin_c.values, et0=ds.et0_mm.values,
                  source=ds.precip_source.values, dates=_dates_iso(ds.time.to_index()),
                  frac=inp.initial_water(inp.year).astype(float))
    for rk in p.rules:
        d = pl.forecast_dates(meth_res, inp.sites, inp.year, rk)
        arrays[f"plantm_{rk}"] = np.array([[_plant_str(x) for x in d[s.id]] for s in inp.sites])   # (cell, member)
    if met and "rad_mj_m2" in ds:
        arrays.update(rad=ds.rad_mj_m2.values, vap=ds.vap_hpa.values, wind2=ds.wind2_ms.values, elev=ds.elev_m.values)
    _atomic_npz(wdir / "run.npz", **arrays)
    meta = {"id": f"seasonal_{b.lead0:%Y%m%d}", "source": "seasonal", "model_label": attrs["model_label"],
            "run": f"{b.lead0}", "obs_end": f"{b.obs_end}", "members": int(P.shape[0]), "season_year": int(inp.year),
            "march_rain": ds.attrs.get("march_rain"), "temperature": ds.attrs.get("temperature_forecast")}
    _atomic_text(wdir / "run.json", json.dumps(meta))


def operational_normal(p, inp, normal_years=None):
    """Whether grid.py's own normal (outputs/crop_engine/grid/benchmark.json, benchmark_dssat.json: the daily update's,
    read only) can stand for the project's: the same varieties and sowing rules, every project cell in it, its
    configuration hash the one grid.py would compute for its cells now (the varieties, the engine and its adapter,
    the soil restrictions, the sowing code, the temperature files on disk), and the normal years 1993-2025.
    → {engine: {"path", "usable", "why"}}; the normal is then taken from it, not simulated again."""
    import hashlib
    from crop_engine import config as C
    from crop_engine import grid as G
    from crop_engine import run_outlook as ro
    out = {}
    if p.raw.get("weather", {}).get("normal_from", "simulate") != "operational":
        return {e: {"usable": False, "why": "the project asks for its own normal (weather.normal_from)"} for e in p.engines}
    _, vs = ro.load_varieties(p.varieties)
    for e, name in (("aquacrop", "benchmark.json"), ("dssat", "benchmark_dssat.json")):
        if e not in p.engines:
            continue
        path = G.GRID_OUT / name
        why = None
        if sorted(p.varieties) != sorted(G.VARIETIES) or sorted(p.rules) != sorted(G.RULES):
            why = "other varieties or sowing rules than grid.py's"
        elif list(normal_years or p.years("normal")) != list(range(C.HIST_YEARS[0], C.HIST_YEARS[1] + 1)):
            why = "other normal years than grid.py's"
        elif not path.exists():
            why = f"no {path}"
        if why is None:
            b = json.loads(path.read_text(encoding="utf-8"))
            missing = [s.id for s in inp.sites if s.id not in b["cells"]]
            if missing:
                why = f"{len(missing)} project cells not in it (e.g. {missing[0]})"
            else:
                sites = []
                for cid in b["cells"]:                                    # the operational cells, by their ids
                    la, lo = (float(x) for x in cid[1:].split("_"))
                    sites.append(G.sites_mod.Site(cid, "", la, lo, "kenya"))
                use = vs if e == "aquacrop" else {vk: vs[vk] for vk in ro.dssat_varieties(dict(vs))}
                h = G.grid_hash(G.RULES, use, sites, inp.year)
                if e == "dssat":
                    h = hashlib.sha1((h + ro.dssat_hash(G.RULES, sites)).encode()).hexdigest()[:12]
                if h != b.get("config_hash"):
                    why = f"its configuration ({b.get('config_hash')}) is not today's ({h})"
        out[e] = {"path": str(path), "usable": why is None, "why": why or "same configuration"}
        log(f"{p.name}: grid.py's {e} normal {'used' if why is None else 'not used: ' + why}")
    return out

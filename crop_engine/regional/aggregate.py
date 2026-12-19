"""
The parts of a regional project → its outputs (all under the project's out folder):

  normal_<engine>.json      the cells' observed-weather seasons and their statistics, in grid.py's benchmark format
                            (config_hash = the project's digest)
  hindcast_<engine>.json    per cell and county: the hindcast's scores against the normal of the same cells
                            (crop_engine.hindcast.scores: rank correlation, RPSS of the terciles, failure BSS and ROC
                            area) and, per county, the rank and detrended correlations of the forecast's median, of
                            the normal and of their difference with the reported county yields (HarvestStat)
  counties_hindcast.csv     the county table of every engine
  counties_normal.csv       the normal's county check against HarvestStat (grid.verify), every engine
  grid.json                 the outlook, written by grid.publish: the Crop outlook tab's format (cells, counties,
                            cells_dssat, counties_dssat, outlines)

County values are grid.py's: the mean of the cells weighted by the unit's crop area in each (grid.area_mean), member
by member (a forecast) or year by year (the normal).
"""
import datetime as dt
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd


def log(m):
    print(f"[{dt.datetime.now():%H:%M:%S}] regional: {m}", flush=True)


def _write_json(path, obj, compact=False):
    path = Path(path)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(obj, separators=(",", ":")) if compact else json.dumps(obj, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def cells_frame(p):
    return pd.DataFrame(json.loads((p.out / "cells.json").read_text(encoding="utf-8")))


def load_parts(p, mode, engine):
    """{cell: {variety: {rule: {year: [outcomes]}}}} of the parts written under this configuration."""
    from crop_engine.regional import runner as R
    root = R.part_path(p.out, mode, engine, 0, 0).parent.parent
    out, n = {}, 0
    if not root.exists():
        return out
    obs_end = None
    if mode == "outlook":                                                # only the parts of the current run
        obs_end = json.loads((p.out / "weather" / "outlook" / "run.json").read_text(encoding="utf-8"))["obs_end"]
    for f in sorted(root.glob("*/*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.get("digest") != p.digest() or d.get("obs_end") != obs_end:
            continue
        n += 1
        for cid, vs in d["cells"].items():
            for vk, rs in vs.items():
                for rk, members in rs.items():
                    out.setdefault(cid, {}).setdefault(vk, {}).setdefault(rk, {})[str(d["year"])] = members
    return out


def normal_stats(parts, varieties, years):
    """grid.py's benchmark cells ({cell: {variety: {rule: {"years": {y: season}, t33, t67, median, ...}}}}) from the
    normal's parts, as run_outlook.bench_stats makes them (without the canopy band, which grid.py drops)."""
    from crop_engine import config as C
    from crop_engine import run_outlook as ro
    out = {}
    for cid, vs in parts.items():
        for vk, rs in vs.items():
            for rk, ys in rs.items():
                seasons = {str(y): {k: ys[str(y)][0].get(k) for k in ("status", "planting", "harvest", "yield_t_ha",
                                                                         "potential_t_ha", "stress_days", "rain_mm",
                                                                         "sowings", "first_planting")}
                           for y in years if str(y) in ys}
                b = {"years": seasons}
                cal = [ro.effective_yield(seasons[str(y)]) for y in years
                       if C.CAL_YEARS[0] <= y <= C.CAL_YEARS[1] and str(y) in seasons]
                allv = [ro.effective_yield(v) for v in seasons.values()]
                b.update(t33=ro._q(cal, 1 / 3), t67=ro._q(cal, 2 / 3), median=ro._q(allv, 0.5), cal_median=ro._q(cal, 0.5),
                         **ro.outcome_rates(list(seasons.values()), varieties[vk]["failure_t_ha"]))
                out.setdefault(cid, {}).setdefault(vk, {})[rk] = b
    return out


def normal(p, engine, varieties):
    """normal_<engine>.json (grid.py's benchmark format) from the parts; None without parts."""
    from crop_engine import config as C
    from crop_engine.regional import runner as R
    years = p.years("normal")
    if R.operational(p, engine):                                          # grid.py's own normal, its project cells
        src = json.loads((p.out / "operational_normal.json").read_text(encoding="utf-8"))[engine]["path"]
        ob = json.loads(Path(src).read_text(encoding="utf-8"))
        ids = set(cells_frame(p).id)
        cells = {cid: {vk: v for vk, v in vs.items() if vk in varieties} for cid, vs in ob["cells"].items() if cid in ids}
        b = {"config_hash": ob["config_hash"], "years": ob["years"], "cal_years": ob["cal_years"], "engine": engine,
             "created": ob["created"], "source": src, "cells": cells}
    else:
        parts = load_parts(p, "normal", engine)
        if not parts:
            return None
        cells = normal_stats(parts, varieties, years)
        b = {"config_hash": p.digest(), "years": years, "cal_years": list(C.CAL_YEARS), "engine": engine,
             "created": dt.datetime.now().astimezone().isoformat(timespec="minutes"), "cells": cells}
    _write_json(p.out / f"normal_{engine}.json", b, compact=True)
    src = f" (grid.py's own: {b['source']})" if b.get("source") else ""
    log(f"{p.name}: normal of {engine}: {len(cells)} cells x {len(b['years'])} years{src} → normal_{engine}.json")
    return b


def _eff(m):
    from crop_engine import grid as G
    return G._eff(m)


def _county_members(fc, cells, county, vk, rk, years):
    """(year, member) area-mean yields of the county's cells, member by member (NaN where no cell has a value)."""
    from crop_engine import grid as G
    rows = [(r.id, r.weights[county]) for r in cells.itertuples() if county in r.weights and r.id in fc]
    out = []
    for y in years:
        m = np.array([[_eff(x) for x in fc[cid][vk][rk][str(y)]] for cid, _ in rows])        # (cell, member)
        out.append(G.area_mean(m, [w for _, w in rows]))
    return np.array(out), len(rows)


def _corr(a, b, years):
    from scipy.stats import pearsonr, spearmanr
    from crop_engine import grid as G
    a, b = np.asarray(a, float), np.asarray(b, float)
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 5 or np.ptp(a[ok]) == 0 or np.ptp(b[ok]) == 0:
        return None, None
    t = np.asarray(years, float)[ok]
    return (round(float(spearmanr(a[ok], b[ok]).correlation), 2),
            round(float(pearsonr(G._detrend(a[ok], t), G._detrend(b[ok], t))[0]), 2))


def hindcast(p, engine, varieties, bench, reported=None, min_years=6):
    """hindcast_<engine>.json: the scores per cell and county (module doc) → the county rows."""
    from crop_engine import grid as G
    from crop_engine import hindcast as H
    fc = load_parts(p, "hindcast", engine)
    if not fc:
        return []
    cells = cells_frame(p)
    cells = cells[cells.id.isin(list(fc))].reset_index(drop=True)
    want = p.years("hindcast")
    out = {"engine": engine, "digest": p.digest(), "reference": f"normal_{engine}.json (the same cells' observed "
           f"weather)", "temperature": p.hindcast_temperature, "cells": {}, "counties": {}}
    rows = []
    for vk, v in varieties.items():
        thr = v["failure_t_ha"]
        for rk in p.rules:
            for cid in fc:
                ys = [y for y in want if str(y) in fc[cid].get(vk, {}).get(rk, {}) and str(y) in bench[cid][vk][rk]["years"]]
                if len(ys) < 3:
                    continue
                f = np.array([[_eff(m) for m in fc[cid][vk][rk][str(y)]] for y in ys])
                o = np.array([_eff(bench[cid][vk][rk]["years"][str(y)]) for y in ys])
                f = np.where(np.isfinite(f), f, np.nanmedian(f))
                out["cells"].setdefault(cid, {}).setdefault(vk, {})[rk] = {
                    "years": ys, "scores": H.scores(f, o, thr), "forecast_median_t_ha": np.median(f, 1).round(3).tolist(),
                    "normal_t_ha": o.round(3).tolist()}
            series = G.county_series(bench, cells, vk, rk, p.years("normal"))
            for county in sorted({c for w in cells.weights for c in w}):
                ys = [y for y in want if all(str(y) in fc[r.id][vk][rk] for r in cells.itertuples() if county in r.weights)]
                if len(ys) < 3:
                    continue
                f, n_cells = _county_members(fc, cells, county, vk, rk, ys)
                normal_all = series[county][0]
                o = np.array([normal_all[p.years("normal").index(y)] for y in ys])
                ok = np.isfinite(o) & np.isfinite(f).all(axis=1)
                ys_ok = [y for y, k in zip(ys, ok) if k]
                sc = H.scores(f[ok], o[ok], thr) if ok.sum() >= 3 else None
                med = np.median(f[ok], axis=1)
                row = {"county": county, "engine": engine, "variety": vk, "rule": rk, "n_cells": n_cells,
                       "area_ha": round(float(sum(r.weights[county] for r in cells.itertuples() if county in r.weights))),
                       "n_years": len(ys_ok), **{f"vs_normal_{k}": (sc or {}).get(k) for k in
                                                 ("spearman", "rpss", "failure_bss", "failure_auc")}}
                rep = (reported or {}).get(county, {})
                ry = [y for y in ys_ok if y in rep]
                row["n_reported"] = len(ry)
                if len(ry) >= min_years:
                    i = [ys_ok.index(y) for y in ry]
                    obs = [rep[y] for y in ry]
                    row["r_forecast_reported"], row["rd_forecast_reported"] = _corr(med[i], obs, ry)
                    row["r_normal_reported"], row["rd_normal_reported"] = _corr(o[ok][i], obs, ry)
                out["counties"].setdefault(county, {}).setdefault(vk, {})[rk] = {
                    **row, "years": ys_ok, "forecast_median_t_ha": med.round(3).tolist(),
                    "forecast_p_failure": (f[ok] < thr).mean(axis=1).round(3).tolist(),
                    "normal_t_ha": o[ok].round(3).tolist(), "scores": sc}
                rows.append(row)
    _write_json(p.out / f"hindcast_{engine}.json", out)
    log(f"{p.name}: hindcast of {engine}: {len(out['cells'])} cells, {len(out['counties'])} counties → hindcast_{engine}.json")
    return rows


def reported_yields(p):
    """{county: {year: t/ha}} of the project's reported yields (HarvestStat; aggregation.reported), or {}."""
    from crop_engine import grid as G
    r = p.reported or {}
    if r.get("source", "harveststat") != "harveststat":
        return {}
    try:
        if r.get("season", "SR") != "SR":
            raise ValueError("only Short Rains yields (grid.harveststat_sr)")
        return G.harveststat_sr(r.get("crop", "maize"))
    except (OSError, ValueError) as exc:
        log(f"no reported yields: {exc}")
        return {}


def table(rows, cols, out=log):
    out(" ".join(f"{c[:14]:>14}" for c in cols))
    for r in rows:
        out(" ".join(f"{_fmt(r.get(c)):>14}" for c in cols))


def _fmt(x):
    if x is None:
        return "—"
    if isinstance(x, float):
        return f"{x:+.2f}" if abs(x) <= 1.5 else f"{x:.0f}"
    return str(x)[:14]


def verify_normal(p, engine, bench, varieties):
    """grid.verify of the normal against the reported yields → county rows."""
    from crop_engine import grid as G
    cells = cells_frame(p)
    cells = cells[cells.id.isin(list(bench["cells"]))].reset_index(drop=True)
    rows = []
    for vk in varieties:
        for rk in p.rules:
            v = G.verify(bench["cells"], cells, vk, rk, bench["years"], crop=(p.reported or {}).get("crop", "maize"))
            for c, r in v.items():
                rows.append({"county": c, "engine": engine, "variety": vk, "rule": rk, "n_years": r["n_years"],
                             "r_rank": r.get("r_rank"), "r_detrended": r.get("r_detrended")})
    return rows


def outlook(p, benches, varieties_by_engine, dest=None):
    """grid.json of the outlook (grid.publish), AquaCrop's members with DSSAT's beside them when both ran."""
    from crop_engine import grid as G
    from crop_engine import run_outlook as ro
    meta0 = json.loads((p.out / "weather" / "outlook" / "run.json").read_text(encoding="utf-8"))
    if "aquacrop" not in benches:
        raise RuntimeError("the outlook is published with AquaCrop's normal (normal_aquacrop.json): run --mode normal")
    vs = varieties_by_engine["aquacrop"]
    out = {}
    for e in ("aquacrop", "dssat"):
        if e not in benches:
            continue
        parts = load_parts(p, "outlook", e)
        members = {cid: {vk: {rk: ys["run"] for rk, ys in rs.items()} for vk, rs in v.items()} for cid, v in parts.items()}
        summ = {cid: {vk: {rk: ro.summarize(m, varieties_by_engine[e][vk], benches[e]["cells"][cid][vk][rk])
                           for rk, m in rs.items()} for vk, rs in v.items()} for cid, v in members.items()}
        out[e] = (members, summ)
    members, summ = out["aquacrop"]
    if "dssat" in out and set(out["dssat"][0]) != set(members):          # e.g. its jobs stopped: AquaCrop's alone
        print(f"regional: DSSAT's outlook has {len(out['dssat'][0])} of {len(members)} cells: left out", flush=True)
        out.pop("dssat")
    every = [m for v in members.values() for rs in v.values() for ms in rs.values() for m in ms]
    meta = {**{k: meta0[k] for k in ("id", "source", "model_label", "run", "obs_end", "members")},
            "low_harvest_index_pct": ro.low_harvest_index(every), "engine": ro.ENGINE,
            "config_hash": benches["aquacrop"]["config_hash"],
            "created": dt.datetime.now().astimezone().isoformat(timespec="minutes"),
            "march_rain": meta0.get("march_rain"), "temperature": meta0.get("temperature"),
            "dssat_config_hash": benches.get("dssat", {}).get("config_hash"), "project": p.name}
    dbench = None
    if "dssat" in out:
        meta["dssat"] = {"members": out["dssat"][0], "summaries": out["dssat"][1]}
        dbench = benches["dssat"]
    cells = cells_frame(p)
    cells = cells[cells.id.isin(list(members))].reset_index(drop=True)
    vk = next(iter(vs))
    v = G.verify(benches["aquacrop"]["cells"], cells, vk, p.rules[0], benches["aquacrop"]["years"],
                 crop=(p.reported or {}).get("crop", "maize"))
    dest = Path(dest or p.out / "grid.json")
    pub = G.publish(cells, summ, members, benches["aquacrop"], meta, {vk: vs[vk]}, p.rules,
                    p.units, v, G.county_outlines(p.units), dest, dbench)
    if p.mapspam_crop != "maiz":                                         # grid.publish speaks of maize
        from crop_engine.regional.spec import MAPSPAM_CROPS
        crop = MAPSPAM_CROPS[p.mapspam_crop]
        pub["meta"]["area_source"] = f"MapSPAM 2020 V2r2 rainfed {crop} harvested area"
        pub["meta"]["caveats"] = [c.replace("rainfed maize", f"rainfed {crop}").replace("maize", crop)
                                  for c in pub["meta"]["caveats"]]
        _write_json(dest, pub, compact=True)
    return pub

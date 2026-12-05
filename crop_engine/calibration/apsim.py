#!/usr/bin/env python3
"""
APSIM's varieties (adapters/apsim_adapter.py, crop_engine/apsim_cultivars.yaml) against the targets the other engines
were calibrated to (CROP_ENGINE.md "Calibration sets", "DSSAT's calibration"). A check, not a fit: it reports how far
APSIM's own cultivars are from each target, so a later calibration starts from numbers.

Phenology:
  - days to maturity at a constant daily mean of the varieties' reference temperature (21 °C, varieties.yaml), with
    no water or nitrogen stress, against the variety's maturity_days (the target of AquaCrop's, WOFOST's and DSSAT's
    phenology);
  - at KARI Kiboko, sown every 14 days in the 2012 dry season (1 Jun – 31 Jul) under full irrigation, in the site's
    ERA5-Land weather: days to flowering against the Kenyan checks of kiboko_v2 (Local Katumani composite silking 53
    days, Duma 43 64.7 days; Ngugi, Collins & Muchira 2013), and days to maturity against AquaCrop's calibrated
    classes there (early maize about 100, medium about 122 days).
Yield without water stress (APSIM's auto-irrigation of the top 60 cm, non-limiting nitrogen; a generic loam, as the
other engines' calibrations):
  - medium maize, Kiboko 2012 dry-season sowings, against Duma 43 well watered (7.76 t/ha), the trial AquaCrop's HI0,
    WOFOST's AMAXTB_scale and DSSAT's G2/G3 were fitted to;
  - early maize, the same sowings and the 2013 ones, against the Local Katumani composite (3.02 t/ha) and the IITA
    2013 Kiboko trials' median (4.5), upper bounds as for the other engines;
  - sorghum, the Short Rains 2012 sowings (20 Oct, 3 and 17 Nov), against AquaCrop's no-water-stress yield there
    (4.97 t/ha, the level WOFOST's and DSSAT's sorghum were matched to).

Writes <out>/result.json (default outputs/crop_engine/calibration/apsim/). Usage:
  python -m crop_engine.calibration.apsim [--workers 2] [--out DIR]
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from crop_engine import config as C
from crop_engine import run_outlook as ro
from crop_engine.adapters import apsim_adapter as apa
from crop_engine.calibration import wofost as cw
from crop_engine.calibration.dssat import LOAM, SITE, SORGHUM_TRAIN, site_weather
from crop_engine.data import era5land
from crop_engine.data.sites import registered_sites

DAYS = 300
FLOWERING = {"maize_early": {"observed_days": 53.0, "source": "Local Katumani composite, days to silking, KARI Kiboko "
                                                             "2012, well watered (Ngugi et al. 2013; kiboko_v2)"},
             "maize_medium": {"observed_days": 64.7, "source": "Duma 43, days to silking, KARI Kiboko 2012, well "
                                                              "watered (Ngugi et al. 2013; kiboko_v2)"}}
MATURITY_AT_KIBOKO = {"maize_early": 100, "maize_medium": 122}        # AquaCrop's calibrated classes there (kiboko_v2)
YIELD = {"maize_medium": [{"year": 2012, "observed_t_ha": 7.76, "role": "the other engines' training target",
                           "source": "Duma 43, well watered, KARI Kiboko 2012 (Ngugi et al. 2013, Table 5)"}],
         "maize_early": [{"year": 2012, "observed_t_ha": 3.02, "role": "check (upper bound)",
                          "source": "Local Katumani composite, well watered, KARI Kiboko 2012 (Ngugi et al. 2013)"},
                         {"year": 2013, "observed_t_ha": 4.5, "role": "check (upper bound)",
                          "source": "IITA 2013 Kiboko trials, median (best 7.4)"}],
         "sorghum": [{"sowings": SORGHUM_TRAIN["sowings"], "observed_t_ha": 4.97, "role": "AquaCrop's level",
                      "source": "AquaCrop's no-water-stress sorghum at Kiboko, SR 2012 sowings (calibration/sorghum)"}]}
OTHER_ENGINES = {"maize_medium": {"aquacrop": 7.75, "wofost": 7.78, "dssat": 7.76},     # CROP_ENGINE.md, fitted
                 "maize_early": {"aquacrop": 6.5, "wofost": 6.2, "dssat": 4.96}}


def log(m):
    print(f"[{dt.datetime.now():%H:%M:%S}] apsim calibration: {m}", flush=True)


def constant_weather(start, tmean, days=DAYS):
    d = pd.date_range(start, periods=days)
    return pd.DataFrame({"tmax": tmean + 1.0, "tmin": tmean - 1.0, "rad_mj_m2": 20.0, "vap_hpa": 15.0, "wind2_ms": 2.0},
                        index=d)


def task(variety, weather, plantings, site, elev):
    """A task of irrigated sowings in `weather` (DataFrame tmax, tmin, rad_mj_m2, vap_hpa, wind2_ms), no rain."""
    dates = weather.index
    M, T = len(plantings), len(dates)
    tile = lambda a: np.tile(np.asarray(a, float), (M, 1))              # noqa: E731
    return {"dates": dates.values, "variety": variety, "layers": LOAM, "initial_frac": 1.0, "lat": site.lat,
            "lon": site.lon, "elev": elev, "source": np.zeros(T), "planting": list(plantings), "rain": np.zeros((M, T)),
            "tmax": tile(weather.tmax), "tmin": tile(weather.tmin), "rad": tile(weather.rad_mj_m2),
            "vap": tile(weather.vap_hpa), "wind2": tile(weather.wind2_ms)}


def run(groups, workers):
    """groups: {name: task} → {name: [outcome per sowing]}, every group in one APSIM run, irrigated."""
    tasks = list(groups.values())
    jobs = [(ti, m, p, True) for ti, t in enumerate(tasks) for m, p in enumerate(t["planting"])]
    got = apsim_jobs(tasks, jobs, workers)
    out = {name: [] for name in groups}
    names = list(groups)
    for j, (ti, m, p, _) in enumerate(jobs):
        df, err = got[j]
        last = pd.DatetimeIndex(tasks[ti]["dates"])[-1].date()
        o = apa.outcome(df, p, last) if df is not None else {"status": "error", "error": err}
        o["planting"] = p.isoformat()
        out[names[ti]].append(o)
    return out


def apsim_jobs(tasks, jobs, workers):
    tasks = [apa._prepared(t) for t in tasks]
    return apa.run_jobs(tasks, jobs, workers, log)


def _days(o, key):
    return (dt.date.fromisoformat(o[key]) - dt.date.fromisoformat(o["planting"])).days if o.get(key) else None


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(float(np.mean(xs)), 2) if xs else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--varieties", nargs="+", default=["maize_early", "maize_medium", "sorghum"])
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--out", help="output folder (default outputs/crop_engine/calibration/apsim)")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not apa.installed():
        log("APSIM is not available (adapters/apsim_adapter.py runner)")
        return 1
    tref, varieties = ro.load_varieties(a.varieties)
    apa.attach(varieties)
    varieties = {vk: v for vk, v in varieties.items() if apa.available(v)}
    site = next(s for s in registered_sites() if s.id == SITE)
    met = era5land.site_met([site], refresh=False)[site.id]
    import fao_water_balance as fw  # noqa: E402
    cal = met[(met.index.year >= C.CAL_YEARS[0]) & (met.index.year <= C.CAL_YEARS[1])]
    elev = float(fw.elevation_from_pressure(float(cal.sp_kpa.mean())))
    groups = {}
    for vk, v in varieties.items():
        groups[(vk, "constant")] = task(v, constant_weather(dt.date(2012, 2, 25), tref), [dt.date(2012, 3, 1)], site, elev)
        for y in (2012, 2013):
            plants = cw.sowings(y)
            groups[(vk, y)] = task(v, site_weather(site, plants[0] - dt.timedelta(days=5)), plants, site, elev)
        if vk == "sorghum":
            plants = [dt.date.fromisoformat(d) for d in SORGHUM_TRAIN["sowings"]]
            groups[(vk, "sr2012")] = task(v, site_weather(site, plants[0] - dt.timedelta(days=5)), plants, site, elev)
    res = run(groups, a.workers)
    out = {"created": dt.datetime.now().astimezone().isoformat(timespec="minutes"), "engine": apa.describe(),
           "site": SITE, "reference_tmean_c": tref, "varieties": {}}
    for vk, v in varieties.items():
        c = res[(vk, "constant")][0]
        k12 = res[(vk, 2012)]
        r = {"cultivar": v["apsim"]["cultivar"],
             "days_to_maturity_at_reference": {"apsim": _days(c, "maturity"), "target": v["maturity_days"],
                                               "status": c["status"]},
             "kiboko_2012_irrigated": {"days_to_flowering": _mean([_days(o, "anthesis") for o in k12]),
                                       "days_to_maturity": _mean([_days(o, "maturity") for o in k12]),
                                       "flowering_target": FLOWERING.get(vk),
                                       "maturity_aquacrop_class": MATURITY_AT_KIBOKO.get(vk)},
             "yield_checks": []}
        log(f"{vk} ({r['cultivar']}): maturity at {tref} °C {r['days_to_maturity_at_reference']['apsim']} days "
            f"(target {v['maturity_days']}); Kiboko 2012 irrigated: flowering {r['kiboko_2012_irrigated']['days_to_flowering']}"
            f" days (check {(FLOWERING.get(vk) or {}).get('observed_days')}), maturity "
            f"{r['kiboko_2012_irrigated']['days_to_maturity']} (AquaCrop's class {MATURITY_AT_KIBOKO.get(vk)})")
        for chk in YIELD.get(vk, []):
            outs = res[(vk, "sr2012")] if "sowings" in chk else res[(vk, chk["year"])]
            ys = [o["yield_t_ha"] for o in outs if o["status"] == "ok"]
            y = _mean(ys)
            hi = _mean([o["yield_t_ha"] / o["biomass_t_ha"] for o in outs if o["status"] == "ok" and o.get("biomass_t_ha")])
            r["yield_checks"].append({**chk, "apsim_t_ha": y, "apsim_harvest_index": hi,
                                      "apsim_biomass_t_ha": _mean([o["biomass_t_ha"] for o in outs if o["status"] == "ok"]),
                                      "n_matured": len(ys), "n": len(outs), "other_engines_t_ha": OTHER_ENGINES.get(vk)})
            log(f"  yield, no water stress {chk.get('year', 'SR 2012')}: {y} t/ha (harvest index {hi}) against "
                f"{chk['observed_t_ha']} ({chk['role']}; {chk['source']})")
        out["varieties"][vk] = r
    dest = Path(a.out) if a.out else C.OUT / "calibration" / "apsim"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "result.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    log(f"→ {dest / 'result.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

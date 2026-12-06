#!/usr/bin/env python3
"""
APSIM's varieties (adapters/apsim_adapter.py, crop_engine/apsim_cultivars.yaml): their calibration (--fit) and its
check against the targets the other engines were calibrated to (CROP_ENGINE.md "Calibration sets", "DSSAT's
calibration", "Fourth engine: APSIM").

The cultivars start from APSIM's own (BASE: APSIM 2026.12.8147's command lists of sc501, Katumani and the Mungbean
Crystal) and change three things, each written into apsim_cultivars.yaml as the cultivar's complete command list:

1. Maize's response to water stress (WATER_RESPONSE, both maize varieties). APSIM NG's maize keeps its radiation use
   efficiency until the water it gets falls below 30 % of its demand (Leaf.Photosynthesis.FW: 0 at a supply / demand
   of 0, 1 at 0.3), so a crop short of water grew 8-12 g of dry matter per kg of water transpired in six of seven dry
   Short Rains at Kiboko (--water; weekly up to 18 g/kg) against 5.9-6.0 g/kg in the wet ones: about twice the
   transpiration efficiency of maize at those vapour pressure deficits (9 Pa / VPD, APSIM's own sorghum and APSIM
   Classic's maize coefficient).
   The response is made linear (1 at a supply / demand of 1), as APSIM's Mungbean and Soybean, APSIM Classic's maize
   and the other three engines (AquaCrop: biomass from transpiration; WOFOST: TRA / TRAMX; DSSAT: SWFAC) grow: the
   water-limited crop then grows 5.7-7.0 g/kg, as much as the unstressed one. A crop without water stress (supply =
   demand) is not changed.
2. Phenology to the classes, as the other engines' (varieties.yaml maturity_days at reference_tmean_c, constant
   daily mean, no stress): maize's post-flowering thermal time (FloweringToGrainFilling and GrainFilling) times one
   factor, its flowering kept (it matches the Kenyan checks at Kiboko); the bean's vegetative phase (to
   FLOWERING_AT_REF days to flowering) and its reproductive phases (to maturity_days), each times one factor.
3. The yield level without water stress: medium maize's grains per cob (as DSSAT's G2) to Duma 43 well watered at
   Kiboko (7.76 t/ha, the other engines' target); the bean's largest leaf (its canopy: the Mungbean's 60 cm2
   trifoliate is a mungbean's; a common bean's is larger) to AquaCrop's bean without water stress over the Kiboko
   Short Rains (automatic irrigation, the benchmark's FAO-onset sowings 1993-2025, their median: about the highest
   Kenyan bush-bean plot of the yields database, 2.2 t/ha). DSSAT's bean (3.95 t/ha there) is reported beside it: the
   Mungbean cannot reach it (its harvest index stays about 0.32; a 180 cm2 leaf gives 2.2 t/ha). Early maize and
   sorghum are checked, not fitted.

The dry bean: APSIM NG has no Phaseolus. It is grown as APSIM's Mungbean (Vigna radiata, the nearest documented
crop: the same tribe, a warm-season, determinate, short-duration grain legume of the same drylands), with
germination and emergence on its vegetative thermal time (base 7.5 °C; the Mungbean's own starts at 20 °C, a common
bean germinates from about 8-10 °C) and the phenology and yield level above. A stand-in, labelled as such.

Checks (default; --fit first fits, then checks):
  - days to flowering and maturity at the reference temperature (21 °C) against the classes;
  - at KARI Kiboko, sown every 14 days in the 2012 dry season (1 Jun - 31 Jul) under full irrigation, in the site's
    ERA5-Land weather: days to flowering against the Kenyan checks of kiboko_v2 (Local Katumani composite silking
    53 days, Duma 43 64.7 days; Ngugi, Collins & Muchira 2013), days to maturity against AquaCrop's classes there;
  - the yields without water stress (APSIM's auto-irrigation of the top 60 cm, non-limiting nitrogen; a generic
    loam): medium maize against Duma 43 (7.76 t/ha); early maize against the Local Katumani composite (3.02) and the
    IITA 2013 median (4.5), upper bounds; sorghum against AquaCrop's at Kiboko SR 2012 (4.97); the bean against AquaCrop's
    and DSSAT's over the Kiboko Short Rains.
  - --water: the water response, at Kiboko in the observed Short Rains (BENCH_YEARS_WATER, FAO onset sowings, rain-fed)
    with APSIM's own response and the linear one: grain, biomass and dry matter per kg of water transpired.

Writes <out>/result.json (and fit.json with --fit; default outputs/crop_engine/calibration/apsim/). Usage:
  python -m crop_engine.calibration.apsim [--fit] [--water] [--workers 2] [--out DIR]
"""
import argparse
import datetime as dt
import json
import re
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
# APSIM 2026.12.8147's own cultivars (the Maize and Mungbean resources' command lists), the calibration's start
BASE = {
    "maize_early": ("Katumani", [
        "[Phenology].Juvenile.Target.FixedValue = 150", "[Phenology].Photosensitive.Target.XYPairs.X = 0, 12.5, 24",
        "[Phenology].Photosensitive.Target.XYPairs.Y = 0, 0, 115", "[Phenology].FlagLeafToFlowering.Target.FixedValue = 10",
        "[Phenology].FloweringToGrainFilling.Target.FixedValue = 120", "[Phenology].GrainFilling.Target.FixedValue = 530",
        "[Cob].DMDemands.Structural.DMDemandFunction.MaximumOrganWt.FixedValue = 14",
        "[Grain].MaximumGrainsPerCob.PotentialMaximumGrainsPerCob.FixedValue = 405",
        "[Grain].MaximumPotentialGrainSize.FixedValue = 0.375"]),
    "maize_medium": ("sc501", [
        "[Phenology].Juvenile.Target.FixedValue = 250", "[Phenology].Photosensitive.Target.XYPairs.X = 0, 12.5, 24",
        "[Phenology].Photosensitive.Target.XYPairs.Y = 0, 0, 264.5", "[Phenology].FlagLeafToFlowering.Target.FixedValue = 10",
        "[Phenology].FloweringToGrainFilling.Target.FixedValue = 170", "[Phenology].GrainFilling.Target.FixedValue = 550",
        "[Cob].DMDemands.Structural.DMDemandFunction.MaximumOrganWt.FixedValue = 14",
        "[Grain].MaximumGrainsPerCob.PotentialMaximumGrainsPerCob.FixedValue = 468",
        "[Grain].MaximumPotentialGrainSize.FixedValue = 0.361"]),
    "bean": ("Crystal", [
        "[Phenology].Vegetative.Target.FixedValue = 520", "[Phenology].EarlyFlowering.Target.FixedValue = 50",
        "[Phenology].EarlyPodDevelopment.Target.FixedValue = 50", "[Phenology].EarlyGrainFilling.Target.FixedValue = 100",
        "[Phenology].MidGrainFilling.Target.FixedValue = 150", "[Phenology].LateGrainFilling.Target.FixedValue = 50",
        "[Phenology].Maturing.Target.FixedValue = 5", "[Phenology].Ripening.Target.FixedValue = 5"]),
}
WATER_RESPONSE = "[Leaf].Photosynthesis.FW.Deficient.XYPairs.X = 0, 1"       # APSIM's maize: 0, 0.3
BEAN_EMERGENCE = ["[Phenology].PreemergThermalTime.Response.X = 7.5, 30, 43, 45",   # the Mungbean's: 9, 14, 20, 40
                  "[Phenology].PreemergThermalTime.Response.Y = 0, 22.5, 22.5, 0"]  # and 0, 0, 0, 15
EXTRA = {"maize_early": [WATER_RESPONSE], "maize_medium": [WATER_RESPONSE], "bean": BEAN_EMERGENCE}
PHASES = {"maize_early": {"maturity": ("FloweringToGrainFilling", "GrainFilling")},
          "maize_medium": {"maturity": ("FloweringToGrainFilling", "GrainFilling")},
          "bean": {"flowering": ("Vegetative",),
                   "maturity": ("EarlyFlowering", "EarlyPodDevelopment", "EarlyGrainFilling", "MidGrainFilling",
                                "LateGrainFilling", "Maturing", "Ripening")}}
# the yield-level parameter (fitted, module doc) and its grid: medium maize's grains per cob (sc501's 468 times
# 0.8-1.2); the bean's largest leaf (m2; the Mungbean's 0.006, a mungbean's trifoliate leaf: a common bean's is larger)
GRAIN = {"maize_medium": "[Grain].MaximumGrainsPerCob.PotentialMaximumGrainsPerCob.FixedValue",
         "bean": "[Leaf].AreaLargestLeaf.FixedValue"}
GRAIN_GRID = {"maize_medium": [374, 421, 468, 515, 562], "bean": [0.006, 0.009, 0.012, 0.015, 0.018]}
FLOWERING_AT_REF = {"bean": {"days": 35, "source": "N2Africa's Kenyan bush-bean trials, 30-40 days to 50 % flowering at "
                                                   "about 1,500 m (calibration/bean.py); AquaCrop's 75-day class about 32"}}
FACTORS = np.round(np.arange(0.6, 1.81, 0.1), 2)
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
                      "source": "AquaCrop's no-water-stress sorghum at Kiboko, SR 2012 sowings (calibration/sorghum)"}],
         "bean": [{"short_rains": True, "role": "AquaCrop's level (the bean's training target); DSSAT's beside it",
                   "source": "AquaCrop's bean (varieties.yaml, AquaCrop's DryBeanGDD) under automatic irrigation (70 % "
                             "of the available water) at Kiboko, the observed Short Rains 1993-2025 sown by the "
                             "benchmark's FAO onset, median; DSSAT's (CROPGRO Canadian Wonder) without water stress in "
                             "the same seasons (climatology_dssat.json potential_t_ha)"}]}
OTHER_ENGINES = {"maize_medium": {"aquacrop": 7.75, "wofost": 7.78, "dssat": 7.76},     # CROP_ENGINE.md, fitted
                 "maize_early": {"aquacrop": 6.5, "wofost": 6.2, "dssat": 4.96}}
_AQUACROP = {}
BENCH_YEARS_WATER = (1999, 2002, 2008, 2012, 2013, 2016, 2018, 1997, 2019)          # dry and wet Short Rains at Kiboko


def log(m):
    print(f"[{dt.datetime.now():%H:%M:%S}] apsim calibration: {m}", flush=True)


# ── cultivar commands ─────────────────────────────────────────────────────────────────────────────────────────────
def _key(c):
    return c.split("=")[0].strip()


def commands(vk, phase=None, grain=None):
    """The complete command list of the variety's cultivar: APSIM's own (BASE), its phases' targets times
    phase[group] (PHASES), the grain parameter (GRAIN) set to `grain`, and EXTRA (module doc)."""
    cmds = [re.sub(r"\s*=\s*", " = ", c, count=1) for c in BASE[vk][1]]
    for group, f in (phase or {}).items():
        for name in PHASES[vk][group]:
            key = f"[Phenology].{name}.Target.FixedValue"
            cmds = [f"{key} = {round(float(c.split('=')[1]) * f, 1)}" if _key(c) == key else c for c in cmds]
    if grain is not None:
        key = GRAIN[vk]
        cmds = [c for c in cmds if _key(c) != key] + [f"{key} = {round(float(grain), 4):g}"]
    return cmds + list(EXTRA.get(vk, []))


def with_commands(variety, cmds):
    v = dict(variety)
    v["apsim"] = dict(variety["apsim"], cultivar=BASE[variety["key"]][0], commands=list(cmds))
    return v


# ── runs ──────────────────────────────────────────────────────────────────────────────────────────────────────────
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


def run(groups, workers, irrigate=True):
    """groups: {name: task} → {name: [outcome per sowing]}, every group in one APSIM run (irrigated by default); each
    outcome with the water the crop transpired (APSIM's leaf water allocation, sowing to harvest)."""
    tasks = [apa._prepared(t) for t in groups.values()]
    jobs = [(ti, m, p, irrigate) for ti, t in enumerate(tasks) for m, p in enumerate(t["planting"]) if p is not None]
    got = apa.run_jobs(tasks, jobs, workers, log)
    out = {name: [] for name in groups}
    names = list(groups)
    for j, (ti, m, p, _) in enumerate(jobs):
        df, err = got[j]
        last = pd.DatetimeIndex(tasks[ti]["dates"])[-1].date()
        crop = apa.CROPS[tasks[ti]["variety"]["aquacrop_crop"]]
        o = apa.outcome(df, p, last, crop) if df is not None else {"status": "error", "error": err}
        if df is not None:
            end = pd.Timestamp(o["harvest"]) if o.get("harvest") else df.Date.iloc[-1]
            w = df[(df.Date >= pd.Timestamp(p)) & (df.Date <= end) & (df.Alive.astype(float) > 0)]
            o["transpiration_mm"] = round(float(w.WA.astype(float).sum()), 1)
        o["planting"] = p.isoformat()
        out[names[ti]].append(o)
    return out


def _days(o, key):
    return (dt.date.fromisoformat(o[key]) - dt.date.fromisoformat(o["planting"])).days if o.get(key) else None


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(float(np.mean(xs)), 2) if xs else None


def _interp(xs, ys, target):
    """The x where the (monotonic) series ys reaches target, by linear interpolation; None outside the range."""
    pts = sorted((y, x) for x, y in zip(xs, ys) if y is not None)
    if not pts or not (pts[0][0] <= target <= pts[-1][0]):
        return None
    yy, xx = zip(*pts)
    return float(np.interp(target, yy, xx))


class Setting:
    """The site, its elevation and weather (ERA5-Land), the varieties with APSIM's settings."""

    def __init__(self, names):
        self.tref, vs = ro.load_varieties(names)
        apa.attach(vs)
        for vk, v in vs.items():
            v["key"] = vk
        self.varieties = {vk: v for vk, v in vs.items() if apa.available(v)}
        self.site = next(s for s in registered_sites() if s.id == SITE)
        met = era5land.site_met([self.site], refresh=False)[self.site.id]
        import fao_water_balance as fw  # noqa: E402
        cal = met[(met.index.year >= C.CAL_YEARS[0]) & (met.index.year <= C.CAL_YEARS[1])]
        self.elev = float(fw.elevation_from_pressure(float(cal.sp_kpa.mean())))

    def constant(self, v):
        return task(v, constant_weather(dt.date(2012, 2, 25), self.tref), [dt.date(2012, 3, 1)], self.site, self.elev)

    def kiboko(self, v, plants, days=DAYS):
        return task(v, site_weather(self.site, plants[0] - dt.timedelta(days=5), days), plants, self.site, self.elev)


def bean_sowings():
    """DSSAT's bean sowings at Kiboko over the observed Short Rains (FAO onset) and its yield without water stress."""
    d = json.loads((C.OUT / "climatology_dssat.json").read_text(encoding="utf-8"))
    ys = d["sites"][SITE]["bean"]["fao-agricultural"]["years"]
    return {y: (dt.date.fromisoformat(m["planting"]), float(m["potential_t_ha"])) for y, m in sorted(ys.items())
            if m.get("planting") and m.get("potential_t_ha") is not None}


def aquacrop_bean(log=log):
    """AquaCrop's bean without water stress at Kiboko: {year: t/ha}, the observed Short Rains (HIST_YEARS) sown by
    the benchmark's FAO onset (compare_engines.tasks_for, first sowing), automatic irrigation at 70 % of the
    available water (calibration/dssat.py IRRIGATED)."""
    if "bean" in _AQUACROP:
        return _AQUACROP["bean"]
    import warnings
    from crop_engine import compare_engines as ce
    from crop_engine.adapters import aquacrop_adapter as aqa
    from crop_engine.calibration.dssat import IRRIGATED
    from crop_engine.data import soil as soil_mod
    from crop_engine.data import weather as W
    warnings.filterwarnings("ignore")
    _, vs = ro.load_varieties(["bean"])
    inp = W.Inputs(refresh=False)
    cells = [(s, g) for s, g in ro.cells(inp.sites) if s.id == SITE]
    tasks, keys = ce.tasks_for(inp, list(range(C.HIST_YEARS[0], C.HIST_YEARS[1] + 1)), cells, vs, ["fao-agricultural"],
                               {s.id: soil_mod.profile(s) for s, _ in cells})
    out = {}
    for t, k in zip(tasks, keys):
        if t["planting"][0] is not None:
            r = aqa.simulate(dict(t, irrigation=dict(IRRIGATED), resow=None))[0]
            if r["status"] == "ok":
                out[str(k[3])] = r["yield_t_ha"]
    log(f"AquaCrop's bean without water stress at Kiboko: median {np.median(list(out.values())):.2f} t/ha ({len(out)} seasons)")
    _AQUACROP["bean"] = out
    return out


def bean_groups(st, v):
    return {y: st.kiboko(v, [p], days=200) for y, (p, _) in bean_sowings().items()}


# ── the fit ───────────────────────────────────────────────────────────────────────────────────────────────────────
def fit(st, workers):
    """Phenology (PHASES) and yield level (GRAIN) of the fitted varieties (module doc) → {variety: fit}."""
    out = {}
    fitted = [vk for vk in PHASES if vk in st.varieties]
    # 1. the bean's flowering: its vegetative phase times f (maturity follows; the reproductive phases come next)
    phase = {vk: {} for vk in fitted}
    for group in ("flowering", "maturity"):
        todo = [vk for vk in fitted if group in PHASES[vk]]
        if not todo:
            continue
        groups = {(vk, f): st.constant(with_commands(st.varieties[vk], commands(vk, {**phase[vk], group: f})))
                  for vk in todo for f in FACTORS}
        res = run(groups, workers)
        for vk in todo:
            key = "anthesis" if group == "flowering" else "maturity"
            target = FLOWERING_AT_REF[vk]["days"] if group == "flowering" else st.varieties[vk]["maturity_days"]
            days = [_days(res[(vk, f)][0], key) for f in FACTORS]
            f = _interp(FACTORS, days, target)
            out.setdefault(vk, {})[f"{group}_grid"] = dict(zip([float(x) for x in FACTORS], days))
            if f is None:
                log(f"{vk}: {group} target {target} days not reached ({min(d for d in days if d)}-{max(d for d in days if d)})")
                f = 1.0
            phase[vk][group] = round(f, 3)
            log(f"{vk}: {group} factor {phase[vk][group]} (target {target} days at {st.tref} °C; {dict(zip(FACTORS, days))})")
    # 2. the yield level: medium maize's grains per cob to Duma 43, the bean's largest leaf to AquaCrop's
    grain = {}
    groups, grids = {}, {}
    if "maize_medium" in fitted:
        grids["maize_medium"] = GRAIN_GRID["maize_medium"]
        for g in grids["maize_medium"]:
            v = with_commands(st.varieties["maize_medium"], commands("maize_medium", phase["maize_medium"], g))
            groups[("maize_medium", g)] = st.kiboko(v, cw.sowings(2012))
    if "bean" in fitted:
        grids["bean"] = GRAIN_GRID["bean"]
        for g in grids["bean"]:
            v = with_commands(st.varieties["bean"], commands("bean", phase["bean"], g))
            for y, t in bean_groups(st, v).items():
                groups[("bean", g, y)] = t
    res = run(groups, workers)
    if "maize_medium" in grids:
        ys = [_mean([o["yield_t_ha"] for o in res[("maize_medium", g)] if o["status"] == "ok"]) for g in grids["maize_medium"]]
        target = YIELD["maize_medium"][0]["observed_t_ha"]
        g = _interp(grids["maize_medium"], ys, target)
        grain["maize_medium"] = round(g) if g is not None else None
        out["maize_medium"]["grain_grid"] = dict(zip(grids["maize_medium"], ys))
        log(f"maize_medium: grains per cob {grain['maize_medium']} (target {target} t/ha; {dict(zip(grids['maize_medium'], ys))})")
    if "bean" in grids:
        dssat = {y: pot for y, (_, pot) in bean_sowings().items()}
        target = round(float(np.median(list(aquacrop_bean().values()))), 2)
        meds = []
        for g in grids["bean"]:
            ys = [res[("bean", g, y)][0]["yield_t_ha"] for y in dssat if res[("bean", g, y)][0]["status"] == "ok"]
            meds.append(round(float(np.median(ys)), 2) if ys else None)
        g = _interp(grids["bean"], meds, target)
        grain["bean"] = round(g, 4) if g is not None else None
        out["bean"]["grain_grid"] = dict(zip(grids["bean"], meds))
        out["bean"].update(target_t_ha=target, dssat_t_ha=round(float(np.median(list(dssat.values()))), 2))
        log(f"bean: largest leaf {grain['bean']} m2 (AquaCrop's median {target} t/ha; {dict(zip(grids['bean'], meds))})")
    for vk in fitted:
        out[vk].update(cultivar=BASE[vk][0], phase_factors=phase[vk], grain=grain.get(vk),
                       commands=commands(vk, phase[vk], grain.get(vk)))
    return out


# ── the check ─────────────────────────────────────────────────────────────────────────────────────────────────────
def check(st, workers):
    groups = {}
    for vk, v in st.varieties.items():
        groups[(vk, "constant")] = st.constant(v)
        for y in (2012, 2013):
            groups[(vk, y)] = st.kiboko(v, cw.sowings(y))
        if vk == "sorghum":
            groups[(vk, "sr2012")] = st.kiboko(v, [dt.date.fromisoformat(d) for d in SORGHUM_TRAIN["sowings"]])
        if vk == "bean":
            for y, t in bean_groups(st, v).items():
                groups[(vk, "sr", y)] = t
    res = run(groups, workers)
    out = {}
    for vk, v in st.varieties.items():
        c = res[(vk, "constant")][0]
        k12 = res[(vk, 2012)]
        r = {"cultivar": v["apsim"]["cultivar"], "commands": v["apsim"].get("commands"),
             "days_to_flowering_at_reference": {"apsim": _days(c, "anthesis"),
                                                "target": (FLOWERING_AT_REF.get(vk) or {}).get("days")},
             "days_to_maturity_at_reference": {"apsim": _days(c, "maturity"), "target": v["maturity_days"],
                                               "status": c["status"]},
             "kiboko_2012_irrigated": {"days_to_flowering": _mean([_days(o, "anthesis") for o in k12]),
                                       "days_to_maturity": _mean([_days(o, "maturity") for o in k12]),
                                       "flowering_target": FLOWERING.get(vk),
                                       "maturity_aquacrop_class": MATURITY_AT_KIBOKO.get(vk)},
             "yield_checks": []}
        log(f"{vk} ({r['cultivar']}): flowering / maturity at {st.tref} °C {r['days_to_flowering_at_reference']['apsim']} / "
            f"{r['days_to_maturity_at_reference']['apsim']} days (target {v['maturity_days']}); Kiboko 2012 irrigated: "
            f"flowering {r['kiboko_2012_irrigated']['days_to_flowering']} days (check "
            f"{(FLOWERING.get(vk) or {}).get('observed_days')}), maturity {r['kiboko_2012_irrigated']['days_to_maturity']} "
            f"(AquaCrop's class {MATURITY_AT_KIBOKO.get(vk)})")
        for chk in YIELD.get(vk, []):
            if chk.get("short_rains"):
                dssat = {y: pot for y, (_, pot) in bean_sowings().items()}
                outs = [res[(vk, "sr", y)][0] for y in dssat]
                ok = [o for o in outs if o["status"] == "ok"]
                y = round(float(np.median([o["yield_t_ha"] for o in ok])), 2) if ok else None
                obs = round(float(np.median(list(aquacrop_bean().values()))), 2)
                chk = dict(chk, dssat_t_ha=round(float(np.median(list(dssat.values()))), 2))
            else:
                outs = res[(vk, "sr2012")] if "sowings" in chk else res[(vk, chk["year"])]
                ok = [o for o in outs if o["status"] == "ok"]
                y, obs = _mean([o["yield_t_ha"] for o in ok]), chk["observed_t_ha"]
            hi = _mean([o["yield_t_ha"] / o["biomass_t_ha"] for o in ok if o.get("biomass_t_ha")])
            r["yield_checks"].append({**chk, "observed_t_ha": obs, "apsim_t_ha": y, "apsim_harvest_index": hi,
                                      "apsim_biomass_t_ha": _mean([o["biomass_t_ha"] for o in ok]),
                                      "n_matured": len(ok), "n": len(outs), "other_engines_t_ha": OTHER_ENGINES.get(vk)})
            log(f"  yield, no water stress {chk.get('year', 'SR 2012' if 'sowings' in chk else 'Short Rains')}: {y} t/ha "
                f"(harvest index {hi}) against {obs} ({chk['role']})")
        out[vk] = r
    return out


def water(st, workers):
    """Medium maize at Kiboko in observed Short Rains (BENCH_YEARS_WATER), rain-fed, with APSIM's own water response
    and the linear one: yield, biomass, transpiration and dry matter per kg of water transpired."""
    from crop_engine import compare_engines as ce
    from crop_engine.data import soil as soil_mod
    from crop_engine.data import weather as W
    inp = W.Inputs(refresh=False)
    cells = [(s, g) for s, g in ro.cells(inp.sites) if s.id == SITE]
    soils = {s.id: soil_mod.profile(s) for s, _ in cells}
    v = st.varieties["maize_medium"]
    lin = v["apsim"].get("commands") or commands("maize_medium")
    own = [c for c in lin if c != WATER_RESPONSE]
    groups = {}
    for name, cmds in (("apsim_own", own), ("linear", lin)):
        tasks, keys = ce.tasks_for(inp, list(BENCH_YEARS_WATER), cells, {"maize_medium": with_commands(v, cmds)},
                                   ["fao-agricultural"], soils)
        for t, k in zip(tasks, keys):
            groups[(name, k[3])] = t
    res = run(groups, workers, irrigate=False)
    out = {}
    for (name, y), (o,) in res.items():
        te = (o["biomass_t_ha"] * 100 / o["transpiration_mm"]) if o.get("transpiration_mm") else None
        out.setdefault(name, {})[str(y)] = {"status": o["status"], "yield_t_ha": o["yield_t_ha"],
                                            "biomass_t_ha": o["biomass_t_ha"], "transpiration_mm": o.get("transpiration_mm"),
                                            "g_per_kg": None if te is None else round(te, 1)}
        log(f"water response {name:9s} {y}: yield {o['yield_t_ha']} t/ha, biomass {o['biomass_t_ha']}, transpired "
            f"{o.get('transpiration_mm')} mm, {None if te is None else round(te, 1)} g/kg")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--varieties", nargs="+", default=["maize_early", "maize_medium", "sorghum", "bean"])
    ap.add_argument("--fit", action="store_true", help="fit phenology and yield level first (fit.json), then check them")
    ap.add_argument("--water", action="store_true", help="also the water-response check at Kiboko (observed weather)")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--out", help="output folder (default outputs/crop_engine/calibration/apsim)")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not apa.installed():
        log("APSIM is not available (adapters/apsim_adapter.py runner)")
        return 1
    st = Setting(a.varieties)
    dest = Path(a.out) if a.out else C.OUT / "calibration" / "apsim"
    dest.mkdir(parents=True, exist_ok=True)
    meta = {"created": dt.datetime.now().astimezone().isoformat(timespec="minutes"), "engine": apa.describe(),
            "site": SITE, "reference_tmean_c": st.tref}
    if a.fit:
        f = fit(st, a.workers)
        (dest / "fit.json").write_text(json.dumps({**meta, "varieties": f}, indent=1, default=str), encoding="utf-8")
        for vk, r in f.items():                    # check what was fitted (apsim_cultivars.yaml is written by hand)
            st.varieties[vk] = with_commands(st.varieties[vk], r["commands"])
        log(f"→ {dest / 'fit.json'}")
    out = {**meta, "varieties": check(st, a.workers)}
    if a.water and "maize_medium" in st.varieties:
        out["water_response"] = water(st, a.workers)
    (dest / "result.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    log(f"→ {dest / 'result.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

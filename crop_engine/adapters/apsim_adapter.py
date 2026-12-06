"""
APSIM Next Generation (Maize, Sorghum; its Mungbean as a stand-in for the dry bean, APSIM NG having no Phaseolus) for
one site, variety and planting rule: a fourth crop engine on the same weather, soil, initial water and sowing dates as
AquaCrop, WOFOST and DSSAT (aquacrop_adapter, wofost_adapter, dssat_adapter), with the same task and outcome
dictionaries. Opt-in: it is not in the published outlook. Its cultivars are calibrated (calibration/apsim.py: maize's
linear water response, the classes' phenology, the yield level; apsim_cultivars.yaml commands; CROP_ENGINE.md
"Fourth engine: APSIM").

Entry points (for compare_engines, run_outlook.run_tasks(..., engine="apsim") and any other orchestrator):
  simulate(task)                     one task → [member outcome dict, ...], as the other adapters
  simulate_many(tasks, workers=2)    many tasks in as few APSIM runs as possible → [[member outcome, ...], ...]
  runner()                           how APSIM is run here: ("native", exe), ("docker", image) or None
  installed()                        runner() is not None
  attach(varieties), available(v)    the varieties APSIM grows (crop_engine/apsim_cultivars.yaml)
A task is the other engines' (wofost_adapter.simulate): dates, rain, tmax, tmin, rad, vap, wind2, source, planting,
resow, variety, layers, initial_frac, lat, lon, elev. APSIM's start-up is slow (seconds, more in Docker), so
simulate_many puts every member, season and site into one .apsimx (one simulation each; at most BATCH a file) and
runs APSIM once per file, with `--cpu-count workers`.

The program: APSIM's own Models (no re-implementation). runner(): APSIM_EXE (a native Models.exe or Models) if set,
else the Docker image APSIM_DOCKER_IMAGE or the pinned one in apsim_cultivars.yaml when it is on this machine (it is
never pulled here: `docker pull apsiminitiative/apsimng:8147`). The run folder (CROP_ENGINE_APSIM_RUNS, default
data/crop_engine/apsim/run) is mounted into the container at /work; it is removed after the results are read unless
CROP_ENGINE_APSIM_KEEP is set. APSIM is under the APSIM General Use Licence (free for non-commercial research).

Weather (one .met file per distinct member weather): year, day, radn (MJ m-2), maxt, mint (°C), rain (mm), vp (hPa),
wind (m/s, 2 m), the latitude, and tav / amp from the task's own temperatures (as DSSAT's TAV and AMP). APSIM computes
its own evaporative demand from them (Priestley-Taylor soil evaporation, its MicroClimate's Penman-Monteith canopy
demand): like DSSAT and WOFOST it needs the radiation, humidity and wind, which the crop weather has whenever
ERA5-Land has been reached (run_outlook.run_engine).

Soil (the site's SoilGrids layers, the layer holding the rooting depth split there): LL15 and DUL the layer's wilting
point and field capacity; SAT and KS from Saxton & Rawls (2006) as WOFOST's and DSSAT's (wofost_adapter._saxton); BD
from SAT (particle density 2.65); AirDry half LL15 above 15 cm, 0.9 × LL15 to 30 cm, LL15 below; the coarse fragments'
share taken out of each layer's water, as AquaCrop's. Crop: LL = LL15, KL 0.06 to 30 cm then 0.06 exp(-0.0012 (mid-
depth mm - 300)) (a fit to APSIM's example maize profile), XF 1 above the variety's rooting depth (varieties.yaml
Zmax, or a restrictive layer) and 0 below, so APSIM roots to the same depth as the other engines. Runoff curve number
(CN2Bare), stage-1 evaporation (U) and drainage (SWCON) by the top layer's texture, DSSAT's values; albedo 0.13. Organic
carbon from organic matter / 1.724. Initial water on the first day (1 Aug): the task's initial_frac of each layer's
available water, as the other engines'.

Crop and management: apsim_cultivars.yaml (crop, cultivar, optional cultivar commands; nitrogen and irrigation).
Sown on the task's date at the variety's plant population, 50 mm deep, 750 mm rows (a variety's row_spacing_mm: the
bean's 500). APSIM's nitrogen balance cannot be
switched off: nitrate at sowing and 35 days after keeps the crop free of nitrogen stress (water-limited, as the other
engines). Harvested when APSIM says the crop is ripe. A task's "potential" (default False here: a second APSIM run)
grows the final sowing again with the top 60 cm refilled to field capacity whenever it falls below 60 % of its
available water: the yield without water stress.

Outcome of a member (as the other adapters: ok, died, failed_establishment, too_late, not_sown, error), from APSIM's
daily report (phenological stage, LAI, above-ground and grain dry weight, water supply and demand):
  failed_establishment  no emergence (stage 3) by the season's end, or a maximum LAI below 5 % canopy cover (0.085,
                        extinction 0.6, as WOFOST's and DSSAT's); its date: the canopy's end, or GERMINATION_DAYS after
                        sowing when the seed never emerged (DSSAT's limit)
  ok                    maturity (stage 10) with at least NO_GRAIN_T_HA of grain
  died                  emerged and established, then no grain at maturity, or the canopy gone before it
  too_late              alive and green (LAI ≥ 0.01) but not mature on the season's last day
Yield: grain dry weight (g/m2 / 100 = t/ha, dry matter, the engine's basis); biomass the above-ground dry weight;
anthesis the flowering date (stage 7; the Mungbean's StartFlowering, stage 4: STAGES). Re-sowing after a failed establishment as the other engines (each round of
re-sowings is one more APSIM run). Water-stress days: days from sowing to harvest whose water supply was below half
the crop's demand (APSIM's leaf water allocation / demand < STRESS_RATIO).
"""
import argparse
import copy
import datetime as dt
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

from crop_engine import config as C
from crop_engine.config import RESOW_MAX, STRESS_RATIO

HERE = Path(__file__).resolve().parent.parent
SETTINGS_FILE = HERE / "apsim_cultivars.yaml"
TEMPLATES = HERE / "apsim"
MANAGER_FILE = TEMPLATES / "crop_engine_manager.cs"
RUNS = Path(os.environ.get("CROP_ENGINE_APSIM_RUNS") or C.CACHE / "apsim" / "run")

CROPS = {"MaizeGDD": "Maize", "SorghumGDD": "Sorghum",       # AquaCrop crop → APSIM crop; APSIM NG has no Phaseolus
         "DryBeanGDD": "Mungbean"}                           # bean: the dry bean is grown as its Mungbean (a stand-in)
K_EXT = 0.6
ESTABLISHED_LAI = -np.log(1 - 0.05) / K_EXT
NO_GRAIN_T_HA = 0.01
GREEN_LAI = 0.01
GERMINATION_DAYS = 15
CANOPY_STEP = 7
# APSIM's stage numbers: maize and sorghum (Flowering is stage 7), Mungbean (StartFlowering is stage 4)
STAGES = {"Maize": {"emergence": 3, "flowering": 7, "maturity": 10},
          "Sorghum": {"emergence": 3, "flowering": 7, "maturity": 10},
          "Mungbean": {"emergence": 3, "flowering": 4, "maturity": 10}}
STAGE = STAGES["Maize"]
BATCH = 500                    # simulations per .apsimx file
TIMEOUT_S = 3600
DOCKER_MEMORY = os.environ.get("CROP_ENGINE_APSIM_MEMORY", "2g")
ROW_KEYS = ("Date", "Stage", "LAI", "Biomass", "Grain", "Alive", "WD", "WA", "Irr")
_SETTINGS = {}
_RUNNER = {}


# ── settings ────────────────────────────────────────────────────────────────────────────────────────────────────────
def settings():
    """crop_engine/apsim_cultivars.yaml (read once per process)."""
    if "s" not in _SETTINGS:
        import yaml
        _SETTINGS["s"] = yaml.safe_load(SETTINGS_FILE.read_text(encoding="utf-8")) or {}
    return _SETTINGS["s"]


def cultivars():
    """{variety key: {crop, cultivar, commands?}}."""
    return settings().get("varieties") or {}


def attach(varieties):
    """The varieties (run_outlook.load_varieties) with their APSIM crop and cultivar as "apsim", where there is one."""
    cv = cultivars()
    for vk, v in varieties.items():
        if vk in cv:
            v["apsim"] = dict(cv[vk])
    return varieties


def available(variety):
    """APSIM grows this variety: an APSIM crop for its AquaCrop crop and a cultivar (apsim_cultivars.yaml, attach)."""
    a = variety.get("apsim") or {}
    return variety.get("aquacrop_crop") in CROPS and bool(a.get("cultivar")) and a.get("crop") == CROPS[variety["aquacrop_crop"]]


def runner():
    """("native", exe) when APSIM_EXE is set (or Models is on the PATH), else ("docker", image) when that image is
    on this machine (APSIM_DOCKER_IMAGE, else apsim_cultivars.yaml's), else None."""
    if "r" in _RUNNER:
        return _RUNNER["r"]
    r = None
    exe = os.environ.get("APSIM_EXE") or shutil.which("Models")
    if exe and Path(exe).exists():
        r = ("native", str(exe))
    else:
        image = os.environ.get("APSIM_DOCKER_IMAGE") or (settings().get("apsim") or {}).get("image")
        if image and shutil.which("docker"):
            try:
                ok = subprocess.run(["docker", "image", "inspect", image], capture_output=True, timeout=60).returncode == 0
            except (OSError, subprocess.SubprocessError):
                ok = False
            r = ("docker", image) if ok else None
    _RUNNER["r"] = r
    return r


def installed():
    return runner() is not None


def describe():
    """A one-line description of the engine as configured here (for results' metadata)."""
    a = settings().get("apsim") or {}
    r = runner()
    how = "not available" if r is None else f"native {r[1]}" if r[0] == "native" else f"Docker {r[1]}"
    return f"APSIM Next Generation {a.get('version', '?')} (Maize, Sorghum, Mungbean as the bean; {how})"


# ── weather ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def tav_amp(dates, tmax, tmin):
    """APSIM's tav (mean temperature) and amp (range of the monthly means), from the series itself (as DSSAT's)."""
    d = pd.DatetimeIndex(dates)
    tmean = (np.asarray(tmax, float) + np.asarray(tmin, float)) / 2
    monthly = pd.Series(tmean, index=d).groupby(d.month).mean()
    return float(np.mean(tmean)), (float(monthly.max() - monthly.min()) if len(monthly) > 1 else 0.0)


def met_file(lat, lon, dates, rain, tmax, tmin, rad, vap_hpa, wind2_ms, name="crop engine"):
    """An APSIM .met file: radn MJ m-2, maxt / mint °C (mint at most maxt), rain mm (≥ 0), vp hPa, wind m/s."""
    d = pd.DatetimeIndex(dates)
    tav, amp = tav_amp(d, tmax, tmin)
    out = ["[weather.met.weather]", f"! {name}",
           f"latitude = {float(lat):.3f} (DECIMAL DEGREES)", f"longitude = {float(lon):.3f} (DECIMAL DEGREES)",
           f"tav = {tav:.2f} (oC) ! mean of the series' daily mean temperature",
           f"amp = {amp:.2f} (oC) ! range of its monthly means",
           "year day radn maxt mint rain vp wind", "() () (MJ/m^2) (oC) (oC) (mm) (hPa) (m/s)"]
    for k, day in enumerate(d):
        tx = float(tmax[k])
        tn = min(float(tmin[k]), tx)
        out.append(f"{day.year} {day.dayofyear} {max(float(rad[k]), 0.0):.2f} {tx:.2f} {tn:.2f} "
                   f"{max(float(rain[k]), 0.0):.2f} {max(float(vap_hpa[k]), 0.1):.2f} {max(float(wind2_ms[k]), 0.0):.2f}")
    return "\n".join(out) + "\n"


# ── soil ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _texture(sand, clay):
    """DSSAT's surface classes (dssat_adapter.soil_file): (stage-1 evaporation mm, drainage fraction, curve number)."""
    if sand > 70:
        return 6.0, 0.6, 70.0
    if clay < 35:
        return 9.0, 0.4, 76.0
    return 12.0, 0.25, 82.0


def soil_layers(layers, root_depth_cm, initial_frac):
    """The APSIM soil layers (module doc) → list of dicts (Thickness mm, BD, AirDry, LL15, DUL, SAT, KS mm/d, KL, XF,
    Carbon %, SW the initial volumetric water)."""
    from dataclasses import replace
    from crop_engine.adapters.wofost_adapter import _saxton
    split = []
    for L in layers:
        if L.top_cm + 5 <= root_depth_cm <= L.bottom_cm - 5:
            split += [replace(L, bottom_cm=root_depth_cm), replace(L, top_cm=root_depth_cm)]
        else:
            split.append(L)
    frac = float(np.clip(initial_frac, 0, 1))
    rows = []
    for L in split:
        ts, _, _, ks = _saxton(L)                                         # ks cm/day
        keep = 1.0 - float(getattr(L, "cfvo", 0.0) or 0.0) / 100.0      # coarse fragments hold no water
        ll, dul = float(L.theta_wp) * keep, float(L.theta_fc) * keep
        sat = max(float(ts) * keep, dul + 0.02)
        bd = float(min(1.9, (1.0 - sat) * 2.65 * 0.99))
        mid = (L.top_cm + L.bottom_cm) / 2 * 10                          # mm
        air = ll * (0.5 if L.bottom_cm <= 15 else 0.9 if L.bottom_cm <= 30 else 1.0)
        rows.append({"Thickness": float((L.bottom_cm - L.top_cm) * 10), "BD": round(bd, 3), "AirDry": round(air, 4),
                     "LL15": round(ll, 4), "DUL": round(dul, 4), "SAT": round(sat, 4), "KS": round(float(ks) * 10, 2),
                     "KL": round(0.06 if mid <= 300 else 0.06 * float(np.exp(-0.0012 * (mid - 300))), 4),
                     "XF": 0.0 if L.top_cm >= root_depth_cm else 1.0,
                     "Carbon": round(max(float(L.om) / 1.724, 0.01), 3),
                     "SW": round(ll + frac * (dul - ll), 4), "sand": float(L.sand), "clay": float(L.clay)})
    return rows


def root_depth_cm(task):
    v = task["variety"]
    root = float((v.get("parameters") or {}).get("Zmax", 2.0)) * 100
    from crop_engine.data.soil import restrictive_cm
    if restrictive_cm(task["layers"]) is not None:
        root = min(root, restrictive_cm(task["layers"]))
    return root


def set_soil(soil, rows, crop, lat, lon):
    """The template's Soil node (in place) with the profile's values on every sub-model."""
    th = [r["Thickness"] for r in rows]
    col = lambda k: [r[k] for r in rows]                                  # noqa: E731
    u, swcon, cn = _texture(rows[0]["sand"], rows[0]["clay"])
    soil.update({"Name": "Soil", "Latitude": float(lat), "Longitude": float(lon), "Site": "crop engine",
                 "DataSource": "SoilGrids 2.0 (crop_engine.data.soil), crop engine pedotransfer"})
    depth = np.cumsum(th) - np.array(th) / 2
    for c in soil["Children"]:
        t = c["$type"]
        if "Thickness" in c:
            c["Thickness"] = th
        if t.startswith("Models.Soils.Physical,"):
            c.update({k: col(k) for k in ("BD", "AirDry", "LL15", "DUL", "SAT", "KS")})
            for k in ("ParticleSizeClay", "ParticleSizeSand", "ParticleSizeSilt", "Rocks", "Texture"):
                c[k] = None
            c["Children"] = [{"$type": "Models.Soils.SoilCrop, Models", "LL": col("LL15"), "KL": col("KL"), "XF": col("XF"),
                              "LLMetadata": None, "KLMetadata": None, "XFMetadata": None, "Name": f"{crop}Soil",
                              "ResourceName": None, "Children": [], "Enabled": True, "ReadOnly": False}]
        elif t.startswith("Models.WaterModel.WaterBalance,"):
            c.update({"SummerU": u, "WinterU": u, "SummerCona": 3.5, "WinterCona": 3.5, "Salb": 0.13, "CN2Bare": cn,
                      "SWCON": [swcon] * len(rows)})
        elif t.startswith("Models.Soils.Organic,"):
            c.update({"Carbon": col("Carbon"), "CarbonUnits": 0, "SoilCNRatio": [12.0] * len(rows),
                      "FBiom": [0.04 if d <= 150 else 0.02 if d <= 600 else 0.01 for d in depth],
                      "FInert": [0.4 if d <= 150 else 0.6 if d <= 300 else 0.8 if d <= 600 else 1.0 for d in depth],
                      "FOM": [round(float(300.0 * np.exp(-d / 400.0)), 2) for d in depth]})
        elif t.startswith("Models.Soils.Chemical,"):
            c.update({"PH": [6.5] * len(rows), "PHUnits": 0})
        elif t.startswith("Models.Soils.Water,"):
            c.update({"InitialValues": col("SW"), "FilledFromTop": False})
        elif t.startswith("Models.Soils.Solute,"):
            ppm = {"NO3": (3.0, 1.5), "NH4": (1.0, 0.5), "Urea": (0.0, 0.0)}.get(c["Name"], (0.0, 0.0))
            c.update({"InitialValues": [ppm[0] if d <= 300 else ppm[1] for d in depth], "InitialValuesUnits": 0})
    return soil


# ── the .apsimx ─────────────────────────────────────────────────────────────────────────────────────────────────────
def template(crop):
    """APSIM's trimmed example simulation for the crop (crop_engine/apsim/<crop>.apsimx: module doc of the settings;
    the Mungbean takes the maize example, its Plant swapped in simulation())."""
    name = ((settings().get("apsim") or {}).get("templates") or {}).get(crop, f"{crop}.apsimx")
    return json.loads((TEMPLATES / name).read_text(encoding="utf-8"))


def _node(type_, name, **kw):
    return {"$type": f"{type_}, Models", "Name": name, "ResourceName": None, "Children": [], "Enabled": True,
            "ReadOnly": False, **kw}


def report_node(crop):
    v = ["[Clock].Today as Date", f"[{crop}].Phenology.Stage as Stage", f"[{crop}].Leaf.LAI as LAI",
         f"[{crop}].AboveGround.Wt as Biomass", f"[{crop}].Grain.Wt as Grain", f"[{crop}].IsAlive as Alive",
         f"[{crop}].Leaf.WaterDemand as WD", f"[{crop}].Leaf.WaterAllocation as WA", "[Irrigation].IrrigationApplied as Irr"]
    return _node("Models.Report", "Report", VariableNames=v, EventNames=["[Clock].DoReport"], GroupByVariableName=None)


def cultivar_name(cfg):
    return f"{cfg['cultivar']}_ce" if cfg.get("commands") else cfg["cultivar"]


def manager_node(crop, cfg, plant, population_m2, irrigate):
    m = settings().get("management") or {}
    p = {"Crop": f"[{crop}]", "SowDate": pd.Timestamp(plant).strftime("%Y-%m-%d"), "CultivarName": cultivar_name(cfg),
         "Population": f"{population_m2:.4f}", "RowSpacing": str(cfg.get("row_spacing_mm", m.get("row_spacing_mm", 750))),
         "SowingDepth": str(m.get("sowing_depth_mm", 50)), "Tillering": str(m.get("sorghum_tillering", 0)),
         "NitrogenKgHa": str(m.get("nitrogen_at_sowing_kg_ha", 200)), "NitrogenTopKgHa": str(m.get("nitrogen_top_kg_ha", 100)),
         "NitrogenTopDays": str(m.get("nitrogen_top_days", 35)), "Irrigate": "1" if irrigate else "0",
         "IrrigationDepth": str(m.get("irrigation_depth_mm", 600)), "IrrigationThreshold": str(m.get("irrigation_threshold", 0.6))}
    return _node("Models.Manager", "CropEngine", CodeArray=MANAGER_FILE.read_text(encoding="utf-8").splitlines(),
                 Parameters=[{"Key": k, "Value": v} for k, v in p.items()])


def _with_cultivar(plant_node, crop, cfg):
    """The Plant node with a cultivar of the crop engine's own, "<cultivar>_ce", when the settings give `commands`
    (the complete command list of that cultivar: copy the base cultivar's from APSIM and change what is fitted); else
    unchanged (the cultivar is APSIM's own, from the crop's resource)."""
    if cfg.get("commands"):
        plant_node["Children"] = [_node("Models.PMF.Cultivar", cultivar_name(cfg), Command=list(cfg["commands"]))]
    return plant_node


def simulation(name, crop, cfg, met_name, start, end, rows, lat, lon, elev, plant, population_m2, irrigate=False):
    """One APSIM simulation (a dict) from the crop's template: the member's weather, the site's soil, the sowing."""
    t = template(crop)
    sim = copy.deepcopy(next(c for c in t["Children"] if c["$type"].startswith("Models.Core.Simulation,")))
    sim["Name"] = name
    for c in sim["Children"]:
        if c["$type"].startswith("Models.Clock,"):
            c["Start"], c["End"] = f"{pd.Timestamp(start):%Y-%m-%d}T00:00:00", f"{pd.Timestamp(end):%Y-%m-%d}T00:00:00"
        elif c["$type"].startswith("Models.Climate.Weather,"):
            c["FileName"] = met_name
        elif c["$type"].startswith("Models.Summary,"):
            c["Verbosity"] = 0                                             # errors only (a smaller output)
        elif c["$type"].startswith("Models.Core.Zone,"):
            c["Altitude"] = float(elev)
            kids = []
            for z in c["Children"]:
                zt = z["$type"]
                if zt.startswith(("Models.Report,", "Models.Manager,", "Models.Core.Folder,")):
                    continue
                if zt.startswith("Models.Soils.Soil,"):
                    set_soil(z, rows, crop, lat, lon)
                elif zt.startswith("Models.Surface.SurfaceOrganicMatter,"):
                    z.update({"InitialResidueMass": 0.0, "InitialResidueName": "none", "InitialResidueType": crop.lower()})
                elif zt.startswith("Models.PMF.Plant,"):
                    if z["Name"] != crop:                                  # a crop grown on another crop's example
                        z.update({"Name": crop, "ResourceName": crop, "Children": []})
                    _with_cultivar(z, crop, cfg)
                kids.append(z)
            if not any(z["$type"].startswith("Models.Irrigation,") for z in kids):
                kids.insert(0, _node("Models.Irrigation", "Irrigation"))
            kids += [report_node(crop), manager_node(crop, cfg, plant, population_m2, irrigate)]
            c["Children"] = kids
    return sim


def apsimx(sims):
    """The .apsimx document: the simulations and a DataStore (the templates' file version)."""
    version = template("Maize")["Version"]
    return {"$type": "Models.Core.Simulations, Models", "Version": version, "Name": "Simulations", "ResourceName": None,
            "Children": [_node("Models.Storage.DataStore", "DataStore", CustomFileName=None)] + list(sims),
            "Enabled": True, "ReadOnly": False}


# ── outputs ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def read_db(path):
    """APSIM's SQLite output → {simulation name: daily DataFrame (ROW_KEYS)}, and {simulation name: [error text]}."""
    con = sqlite3.connect(str(path))
    try:
        names = dict(con.execute("SELECT ID, Name FROM _Simulations").fetchall())
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        frames = {}
        if "Report" in tables:
            df = pd.read_sql("SELECT * FROM Report", con)
            df["Date"] = pd.to_datetime(df["Date"])
            for sid, g in df.groupby("SimulationID"):
                frames[names.get(int(sid))] = g[[k for k in ROW_KEYS if k in g]].sort_values("Date").reset_index(drop=True)
        errors = {}
        if "_Messages" in tables:
            for sid, text, level in con.execute("SELECT SimulationID, Message, MessageType FROM _Messages"):
                if level == 0:                                             # APSIM's error messages
                    errors.setdefault(names.get(int(sid)), []).append(str(text)[:300])
        return frames, errors
    finally:
        con.close()


def _first(df, mask):
    d = df.Date[mask]
    return d.iloc[0].date() if len(d) else None


def outcome(df, plant, last_day, crop="Maize"):
    """A member's outcome from its daily report (module doc); `crop` the APSIM crop (its stage numbers, STAGES)."""
    STAGE = STAGES[crop]
    plant = pd.Timestamp(plant)
    life = df[df.Date >= plant]
    alive = life[life.Alive.astype(float) > 0]
    emerged = _first(alive, alive.Stage >= STAGE["emergence"])
    flowered = _first(alive, alive.Stage >= STAGE["flowering"])
    matured = _first(life, life.Stage >= STAGE["maturity"])
    laix = float(alive.LAI.max()) if len(alive) else 0.0
    grain = float(alive.Grain.max()) / 100.0 if len(alive) else 0.0           # g/m2 → t/ha
    biomass = float(alive.Biomass.max()) / 100.0 if len(alive) else 0.0
    last = pd.Timestamp(last_day)
    if emerged is None or laix < ESTABLISHED_LAI:
        status = "failed_establishment"
        if emerged is None:
            harvest = (plant + pd.Timedelta(days=GERMINATION_DAYS)).date()
        else:
            peak = alive.LAI.idxmax()
            gone = alive.loc[peak:][alive.loc[peak:].LAI < GREEN_LAI]
            harvest = gone.Date.iloc[0].date() if len(gone) else (alive.Date.iloc[-1].date() if len(alive) else None)
    elif matured is not None:
        status, harvest = ("ok" if grain >= NO_GRAIN_T_HA else "died"), matured
    else:
        end = alive.iloc[-1] if len(alive) else None
        green = end is not None and float(end.LAI) >= GREEN_LAI and end.Date >= last
        if green:
            status, harvest = "too_late", last.date()
        else:
            status = "died"
            peak = alive.LAI.idxmax()
            gone = alive.loc[peak:][alive.loc[peak:].LAI < GREEN_LAI]
            harvest = gone.Date.iloc[0].date() if len(gone) else alive.Date.iloc[-1].date()
    return dict(status=status, yield_t_ha=round(grain if status in ("ok", "died") else 0.0, 3),
                biomass_t_ha=round(biomass, 3), harvest=None if harvest is None else harvest.isoformat(),
                emergence=None if emerged is None else emerged.isoformat(),
                anthesis=None if flowered is None else flowered.isoformat(),
                maturity=None if matured is None else matured.isoformat(),
                max_lai=round(laix, 2), max_canopy=round(float(1 - np.exp(-K_EXT * laix)), 3))


def member(task, m, plant, df, dates, error=None):
    """The member's outcome dict, as the other adapters' (status, yield, biomass, harvest, canopy, stress days, rain,
    the rain's sources over the season, the weekly canopy for the canopy band)."""
    r = dict(member=m + 1, planting=plant.isoformat(), status="error", yield_t_ha=0.0, potential_t_ha=None,
             biomass_t_ha=None, harvest=None, max_canopy=None, stress_days=None, rain_mm=None, sources=None)
    if df is None or not len(df):
        return dict(r, error=f"APSIM did not run this member ({error or 'no report'})")
    o = outcome(df, plant, dates[-1].date(), CROPS[task["variety"]["aquacrop_crop"]])
    r.update(o)
    kh = int(dates.get_indexer([pd.Timestamp(o["harvest"])])[0]) if o["harvest"] else len(dates) - 1
    kh = kh if kh >= 0 else len(dates) - 1
    k0 = max(int(dates.get_indexer([pd.Timestamp(plant)])[0]), 0)
    season = slice(k0, kh + 1)
    r["rain_mm"] = round(float(np.asarray(task["rain"][m])[season].sum()), 1)
    w = df[(df.Date >= pd.Timestamp(plant)) & (df.Date <= pd.Timestamp(o["harvest"] or dates[-1])) & (df.Alive.astype(float) > 0)]
    if "WD" in w and "WA" in w:
        demand = w.WD.astype(float).values
        supply = w.WA.astype(float).values
        r["stress_days"] = int(((demand > 0.05) & (supply < STRESS_RATIO * demand)).sum())   # demand in mm
    r["irrigation_mm"] = round(float(df.Irr.astype(float).sum()), 1) if "Irr" in df else 0.0
    r["sources"] = np.bincount(np.asarray(task["source"])[season].astype(int), minlength=6).tolist()
    lai = pd.Series(df.LAI.astype(float).values * (df.Alive.astype(float).values > 0), index=pd.DatetimeIndex(df.Date))
    s = lai.reindex(dates).fillna(0.0).values
    canopy = np.zeros(len(dates), np.float32)
    canopy[: kh + 1] = (1 - np.exp(-K_EXT * s))[: kh + 1]
    r["_canopy"] = canopy[::CANOPY_STEP]
    return r


# ── runs ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _population_m2(task):
    v = task["variety"]
    pop = (task.get("kw") or {}).get("PlantPop") or (v.get("parameters") or {}).get("PlantPop")
    if not pop:
        from aquacrop.entities.crop import crop_params
        pop = crop_params[v["aquacrop_crop"]]["PlantPop"]
    return float(pop) / 10000.0


def _key(*arrays):
    h = hashlib.sha1()
    for a in arrays:
        h.update(np.ascontiguousarray(np.asarray(a, np.float32)).tobytes())
    return h.hexdigest()[:16]


def run_apsim(folder, files, workers):
    """Run APSIM on the .apsimx files in `folder` (native or Docker) → the CompletedProcess."""
    r = runner()
    if r is None:
        raise RuntimeError("APSIM is not available: set APSIM_EXE, or pull the Docker image "
                           f"({(settings().get('apsim') or {}).get('image')})")
    cpus = max(int(workers), 1)
    if r[0] == "native":
        cmd = [r[1]] + [str(folder / f) for f in files] + ["--cpu-count", str(cpus)]
    else:
        cmd = ["docker", "run", "--rm", "--cpus", str(cpus), "--memory", DOCKER_MEMORY,
               "-v", f"{Path(folder).resolve()}:/work", "-w", "/work", r[1]] + [f"/work/{f}" for f in files] \
            + ["--cpu-count", str(cpus)]
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    return subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT_S, stdin=subprocess.DEVNULL,
                          errors="replace", env=env)


def run_jobs(tasks, jobs, workers=2, log=None):
    """jobs: [(task index, member, planting date, irrigate)] → {job index: (daily DataFrame or None, error or None)}.
    One folder; the members' weather files written once per distinct weather; BATCH simulations per .apsimx; APSIM
    run once over all the files."""
    if not jobs:
        return {}
    RUNS.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="a", dir=RUNS))
    try:
        mets, soils, sims = {}, {}, []
        for j, (ti, m, plant, irrigate) in enumerate(jobs):
            t = tasks[ti]
            dates = pd.DatetimeIndex(t["dates"])
            wk = _key(t["rain"][m], t["tmax"][m], t["tmin"][m], t["rad"][m], t["vap"][m], t["wind2"][m], [t["lat"], t["lon"]],
                      dates.asi8)
            if wk not in mets:
                mets[wk] = f"w{len(mets):05d}.met"
                (folder / mets[wk]).write_text(met_file(t["lat"], t.get("lon", 0.0), dates, t["rain"][m], t["tmax"][m],
                                                        t["tmin"][m], t["rad"][m], t["vap"][m], t["wind2"][m]),
                                               encoding="ascii")
            root = root_depth_cm(t)
            sk = (id(t["layers"]), root, round(float(t["initial_frac"]), 4))
            if sk not in soils:
                soils[sk] = soil_layers(t["layers"], root, t["initial_frac"])
            v = t["variety"]
            crop = CROPS[v["aquacrop_crop"]]
            sims.append(simulation(f"j{j}", crop, v["apsim"], mets[wk], dates[0], dates[-1], soils[sk], t["lat"],
                                   t.get("lon", 0.0), t.get("elev", 0.0), plant, _population_m2(t), irrigate))
        files = []
        for b in range(0, len(sims), BATCH):
            f = f"batch{b // BATCH:03d}.apsimx"
            (folder / f).write_text(json.dumps(apsimx(sims[b:b + BATCH])), encoding="utf-8")
            files.append(f)
        t0 = time.time()
        proc = run_apsim(folder, files, workers)
        if log:
            log(f"APSIM: {len(sims)} simulations in {len(files)} file(s), {time.time() - t0:.0f} s (exit {proc.returncode})")
        frames, errors = {}, {}
        for f in files:
            db = folder / f.replace(".apsimx", ".db")
            if db.exists():
                fr, er = read_db(db)
                frames.update(fr)
                errors.update(er)
        said = " | ".join(ln.strip() for ln in ((proc.stdout or "") + "\n" + (proc.stderr or "")).splitlines()
                          if ln.strip() and not ln.strip().startswith("at "))[:300]
        out = {}
        for j in range(len(jobs)):
            df = frames.get(f"j{j}")
            err = "; ".join(errors.get(f"j{j}", [])) or (None if df is not None else f"exit {proc.returncode}: {said or 'no output'}")
            out[j] = (df if df is not None and not errors.get(f"j{j}") else None, err)
        return out
    finally:
        if not os.environ.get("CROP_ENGINE_APSIM_KEEP"):
            shutil.rmtree(folder, ignore_errors=True)


def _prepared(task):
    dates = pd.DatetimeIndex(task["dates"])
    M, T = len(task["planting"]), len(dates)
    return dict(task, **{k: np.broadcast_to(np.asarray(task[k], np.float64), (M, T))
                         for k in ("tmax", "tmin", "rad", "vap", "wind2", "rain")})


def simulate_many(tasks, workers=2, log=None):
    """Every task's members (module doc), in as few APSIM runs as there are re-sowing rounds (plus one for the yield
    without water stress, where a task asks for it) → [[member outcome dict, ...] per task]."""
    tasks = [_prepared(t) for t in tasks]
    for t in tasks:
        if not available(t["variety"]):
            raise ValueError(f"no APSIM crop and cultivar for {t['variety'].get('label')} (apsim_cultivars.yaml, attach)")
    dates_of = [pd.DatetimeIndex(t["dates"]) for t in tasks]
    res = [[None] * len(t["planting"]) for t in tasks]
    jobs = [(ti, m, p, False) for ti, t in enumerate(tasks) for m, p in enumerate(t["planting"]) if p is not None]
    got = run_jobs(tasks, jobs, workers, log)
    sowings = {}
    for j, (ti, m, p, _) in enumerate(jobs):
        df, err = got[j]
        res[ti][m] = member(tasks[ti], m, p, df, dates_of[ti], err)
        sowings[(ti, m)] = 1
    for _ in range(RESOW_MAX):                                            # re-sowing rounds after failed establishment
        again = []
        for ti, t in enumerate(tasks):
            resow = t.get("resow") or [[] for _ in t["planting"]]
            for m, r in enumerate(res[ti]):
                if r is None or r["status"] != "failed_establishment" or not r.get("harvest"):
                    continue
                died = dt.date.fromisoformat(r["harvest"])
                later = [d for d in resow[m] if d > died]
                if later:
                    again.append((ti, m, later[0], False))
        if not again:
            break
        got = run_jobs(tasks, again, workers, log)
        for j, (ti, m, p, _) in enumerate(again):
            df, err = got[j]
            new = member(tasks[ti], m, p, df, dates_of[ti], err)
            if new["status"] in ("too_late", "error"):
                res[ti][m]["_final"] = True
                continue
            first = res[ti][m].get("first_planting") or res[ti][m]["planting"]
            res[ti][m] = dict(new, first_planting=first)
            sowings[(ti, m)] += 1
    pot = [(ti, m, dt.date.fromisoformat(r["planting"]), True) for ti, t in enumerate(tasks)
           if t.get("potential", False) and t.get("water", True)
           for m, r in enumerate(res[ti]) if r is not None and r["status"] in ("ok", "died", "failed_establishment")]
    if pot:
        got = run_jobs(tasks, pot, workers, log)
        for j, (ti, m, p, _) in enumerate(pot):
            df, _ = got[j]
            if df is not None:
                o = outcome(df, p, dates_of[ti][-1].date(), CROPS[tasks[ti]["variety"]["aquacrop_crop"]])
                res[ti][m]["potential_t_ha"] = o["yield_t_ha"] if o["status"] in ("ok", "died") else 0.0
    out = []
    for ti, t in enumerate(tasks):
        rows = []
        for m, plant in enumerate(t["planting"]):
            if plant is None:
                rows.append(dict(member=m + 1, planting=None, status="not_sown", yield_t_ha=0.0, potential_t_ha=None,
                                 biomass_t_ha=None, harvest=None, max_canopy=None, stress_days=None, rain_mm=None,
                                 sources=None, sowings=0))
                continue
            r = res[ti][m]
            r.pop("_final", None)
            r["sowings"] = sowings[(ti, m)]
            rows.append(r)
        out.append(rows)
    return out


def simulate(task):
    """One task → its members' outcomes (as the other adapters' simulate)."""
    return simulate_many([task], workers=int(os.environ.get("CROP_ENGINE_APSIM_CPUS", "1")))[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="say how APSIM would be run here")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(describe())
    return 0 if installed() or not a.check else 1


if __name__ == "__main__":
    sys.exit(main())

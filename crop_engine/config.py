"""Paths, periods and scenario choices shared by the crop engine."""
import os
import sys
from pathlib import Path

# The checkout holding data/ and outputs/: this one, or CROP_ENGINE_BASE (e.g. code in a git worktree run against the
# main checkout's data; the worktree's own varieties.yaml is still used)
BASE = Path(os.environ.get("CROP_ENGINE_BASE") or Path(__file__).resolve().parent.parent).resolve()
SCRIPTS = BASE / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

CACHE = BASE / "data" / "crop_engine"            # downloaded site series (not committed)
OUT = BASE / "outputs" / "crop_engine"           # weather inputs and results (not committed)
WEATHER_OUT = OUT / "weather"
RESULTS_OUT = OUT / "results"
VARIETIES_FILE = Path(__file__).with_name("varieties.yaml")
DASHBOARD_OUT = BASE / "frontend" / "public" / "tracker" / "data" / "crop"   # Crop outlook tab (published daily)

CAL_YEARS = (1993, 2016)                         # the platform's calibration years: terciles of the benchmark
HIST_YEARS = (1993, 2025)                        # seasons with observed weather for the benchmark (season y: 1 Aug y – 31 Mar y+1)

# The crop season: 1 Aug (the FAO water balance's start) to SEASON_END of the next year (month, day). Past the FAO
# water balance's 28 Feb (its cessation search end), so a medium-maturity crop sown in November can mature; the
# onset and cessation forecasts keep their own windows. March rain is climatological (data/weather.py).
SEASON_END = (3, 31)

# Planting rules: the platform's onset methods (forecast_runs.Methods keys) used as sowing dates
PLANTING_RULES = {
    "rule1": dict(method="1", label="Agri rule 1 onset"),
    "fao-agricultural": dict(method="fao-agricultural", label="FAO agricultural onset"),
}

# Re-sowing after a failed establishment (the seedlings dried out after a false start): at the next day that meets
# Agri rule 1's onset criteria after the crop died (by the rules' search end, 15 Jan), as a farmer re-sows after the
# next good rain; at most RESOW_MAX times, and only while the variety can still mature by the season's end (SEASON_END).
# Twice since November 2026 (once before): in Kisii the 2026 crop sown on 15 Aug and re-sown on 13 Sep both died
# in a dry spell, the outcome was a failure in every member, and a third sowing (22 Sep, 6 Oct) grew 4.6-6.4 t/ha:
# after two false starts a farmer sows again while the season allows.
RESOW_RULE = 1
RESOW_MAX = 2

# Per-day source of the rainfall (precip_source) and of temperature / ET0 (met_source)
PRECIP_SOURCES = ["obs_final", "obs_prelim", "gap", "forecast", "seasonal", "climatology"]
MET_SOURCES = ["era5land", "climatology", "seasonal", "forecast"]   # seasonal: ECMWF SEAS5; forecast: the run's
                                                                    # sub-seasonal model (both bias-corrected)

# AquaCrop soil compartments: 2 m, finer near the surface (SoilGrids layers reach 200 cm)
SOIL_DZ = [0.1] * 12 + [0.2] * 4
# Irrigation: the engines give the net depth reaching the soil; the water drawn from a pan, tank or river is shown as
# net / IRRIGATION_EFFICIENCY (furrow or bucket irrigation on smallholder fields, an assumed level)
IRRIGATION_EFFICIENCY = 0.75

# Water-stress day: transpiration below this fraction of its potential on a day with potential >= 0.5 mm
STRESS_RATIO = 0.5

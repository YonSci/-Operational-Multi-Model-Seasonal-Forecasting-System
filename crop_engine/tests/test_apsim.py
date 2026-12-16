"""The APSIM adapter's file writers, cultivar mapping and output readers (adapters/apsim_adapter.py), without APSIM;
and APSIM itself where it is available here (a native Models or the Docker image): skipped otherwise."""
import datetime as dt
import inspect
import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from crop_engine import run_outlook as ro
from crop_engine.adapters import apsim_adapter as ap
from crop_engine.data.soil import Layer

REF = Path(__file__).resolve().parent / "reference"

LAYERS = [Layer(0, 5, 45, 25, 2.0, 5, 0.28, 0.14), Layer(5, 15, 44, 26, 1.8, 5, 0.28, 0.14),
          Layer(15, 30, 42, 28, 1.5, 6, 0.29, 0.15), Layer(30, 60, 40, 30, 1.0, 6, 0.30, 0.16),
          Layer(60, 100, 40, 32, 0.8, 8, 0.31, 0.17), Layer(100, 200, 40, 33, 0.6, 8, 0.31, 0.18)]


def _varieties():
    _, vs = ro.load_varieties()
    return ap.attach(vs)


def test_met_file_columns_units_and_constants():
    dates = pd.date_range("2026-12-30", periods=4)
    txt = ap.met_file(-2.21, 37.72, dates, [0, 12.5, -1, 3], [30, 31, 29, 28], [17, 18, 19, 30],
                      [22, 20, 21, 19], [16.0, 17.0, 18.0, 19.0], [2.0, 1.5, 1.0, 3.0])
    lines = txt.splitlines()
    assert lines[0] == "[weather.met.weather]"
    assert any(ln.startswith("latitude = -2.210") for ln in lines)
    head = lines.index("year day radn maxt mint rain vp wind")
    assert lines[head + 1] == "() () (MJ/m^2) (oC) (oC) (mm) (hPa) (m/s)"
    rows = [ln.split() for ln in lines[head + 2:]]
    assert [(r[0], r[1]) for r in rows] == [("2026", "364"), ("2026", "365"), ("2027", "1"), ("2027", "2")]
    assert rows[1] == ["2026", "365", "20.00", "31.00", "18.00", "12.50", "17.00", "1.50"]
    assert rows[2][5] == "0.00"                                          # negative rain clipped
    assert rows[3][4] == "28.00"                                         # Tmin above Tmax: clipped to it
    tav = float(next(ln for ln in lines if ln.startswith("tav")).split()[2])
    assert tav == pytest.approx(np.mean([(30 + 17) / 2, (31 + 18) / 2, (29 + 19) / 2, (28 + 30) / 2]), abs=0.01)   # as given


def test_soil_layers_split_roots_and_water():
    rows = ap.soil_layers(LAYERS, root_depth_cm=150, initial_frac=0.25)
    assert [r["Thickness"] for r in rows] == [50, 100, 150, 300, 400, 500, 500]   # 100-200 cm split at 150 cm
    assert sum(r["Thickness"] for r in rows) == 2000
    assert [r["XF"] for r in rows] == [1, 1, 1, 1, 1, 1, 0]               # no roots below the rooting depth
    for r in rows:
        assert r["AirDry"] <= r["LL15"] < r["DUL"] < r["SAT"] <= 1 - r["BD"] / 2.65 + 1e-9
        assert r["SW"] == pytest.approx(r["LL15"] + 0.25 * (r["DUL"] - r["LL15"]), abs=1e-3)
        assert r["KS"] > 0 and 0 < r["KL"] <= 0.06
    assert rows[0]["LL15"] == pytest.approx(0.14 * 0.95, abs=1e-4)       # coarse fragments (5 %) hold no water
    assert rows[0]["AirDry"] == pytest.approx(0.5 * rows[0]["LL15"], abs=1e-4)
    assert rows[0]["Carbon"] == pytest.approx(2.0 / 1.724, abs=1e-3)
    assert rows[-1]["KL"] < rows[3]["KL"] < rows[0]["KL"]


def test_cultivar_mapping_and_isolation():
    vs = _varieties()
    assert {vk: (v["apsim"]["crop"], v["apsim"]["cultivar"]) for vk, v in vs.items() if "apsim" in v} == {
        "maize_early": ("Maize", "Katumani"), "maize_medium": ("Maize", "sc501"), "sorghum": ("Sorghum", "early"),
        "bean": ("Mungbean", "Crystal")}                                  # no Phaseolus in APSIM NG: the Mungbean
    assert [vk for vk, v in vs.items() if ap.available(v)] == ["maize_early", "maize_medium", "sorghum", "bean"]
    assert ap.CROPS["DryBeanGDD"] == "Mungbean"
    # the other engines' configuration hashes never read APSIM's settings: they are not rebuilt when it changes
    for fn in (ro.config_hash, ro.wofost_hash, ro.dssat_hash):
        assert "apsim" not in inspect.getsource(fn).lower()


def test_simulation_from_the_template():
    vs = _varieties()
    v = vs["maize_medium"]
    rows = ap.soil_layers(LAYERS, 150, 0.4)
    sim = ap.simulation("j7", "Maize", v["apsim"], "w00003.met", dt.date(2026, 8, 1), dt.date(2027, 3, 31), rows,
                        -2.21, 37.72, 975.0, dt.date(2026, 10, 29), 4.4444, irrigate=False)
    doc = ap.apsimx([sim])
    assert doc["Version"] >= 224 and doc["Children"][0]["$type"].startswith("Models.Storage.DataStore")
    json.dumps(doc)                                                        # serialisable
    kids = {c["$type"].split(",")[0]: c for c in sim["Children"]}
    assert kids["Models.Clock"]["Start"] == "2026-08-01T00:00:00" and kids["Models.Clock"]["End"] == "2027-03-31T00:00:00"
    assert kids["Models.Climate.Weather"]["FileName"] == "w00003.met"
    zone = kids["Models.Core.Zone"]
    ztypes = [z["$type"].split(",")[0] for z in zone["Children"]]
    assert ztypes.count("Models.Manager") == 1 and ztypes.count("Models.Report") == 1     # the examples' are gone
    assert "Models.Irrigation" in ztypes and "Models.PMF.Plant" in ztypes
    soil = next(z for z in zone["Children"] if z["$type"].startswith("Models.Soils.Soil,"))
    th = [r["Thickness"] for r in rows]
    for c in soil["Children"]:
        if "Thickness" in c:
            assert c["Thickness"] == th, c["Name"]                         # every soil model on the same layers
    phys = next(c for c in soil["Children"] if c["$type"].startswith("Models.Soils.Physical,"))
    assert phys["Children"][0]["Name"] == "MaizeSoil" and phys["Children"][0]["XF"][-1] == 0.0
    water = next(c for c in soil["Children"] if c["$type"].startswith("Models.Soils.Water,"))
    assert water["InitialValues"] == [r["SW"] for r in rows]
    man = next(z for z in zone["Children"] if z["$type"].startswith("Models.Manager,"))
    p = {d["Key"]: d["Value"] for d in man["Parameters"]}
    assert p["SowDate"] == "2026-10-29" and p["CultivarName"] == "sc501_ce" and p["Crop"] == "[Maize]"
    assert float(p["Population"]) == pytest.approx(4.4444) and p["Irrigate"] == "0"
    assert any("Crop.Sow(" in ln for ln in man["CodeArray"])
    rep = next(z for z in zone["Children"] if z["$type"].startswith("Models.Report,"))
    assert "[Maize].Phenology.Stage as Stage" in rep["VariableNames"] and rep["EventNames"] == ["[Clock].DoReport"]


def test_calibrated_cultivars():
    """apsim_cultivars.yaml carries the calibration's command lists (calibration/apsim.py): APSIM's own cultivar with
    the fitted phases and yield level, maize's linear water response, the bean's emergence."""
    from crop_engine.calibration import apsim as ca
    vs = _varieties()
    for vk in ("maize_early", "maize_medium", "bean"):
        cmds = vs[vk]["apsim"]["commands"]
        keys = [c.split("=")[0].strip() for c in cmds]
        assert len(keys) == len(set(keys)), vk                              # each parameter set once
        assert {c.split("=")[0].strip() for c in ca.BASE[vk][1]} <= set(keys), vk   # every one of APSIM's own
        assert ap.cultivar_name(vs[vk]["apsim"]) == ca.BASE[vk][0] + "_ce"
    for vk in ("maize_early", "maize_medium"):
        assert ca.WATER_RESPONSE in vs[vk]["apsim"]["commands"]
    assert set(ca.BEAN_EMERGENCE) <= set(vs["bean"]["apsim"]["commands"])
    assert "commands" not in vs["sorghum"]["apsim"]                      # sorghum is APSIM's own
    v = {c.split("=")[0].strip(): c.split("=")[1].strip() for c in vs["maize_medium"]["apsim"]["commands"]}
    assert float(v["[Phenology].GrainFilling.Target.FixedValue"]) > 550     # lengthened to the 142-day class
    assert float(v["[Phenology].Juvenile.Target.FixedValue"]) == 250        # flowering kept
    # the builder: phases scaled, the yield parameter set, the extras appended
    c = ca.commands("maize_medium", {"maturity": 1.2}, 500)
    assert "[Phenology].FloweringToGrainFilling.Target.FixedValue = 204.0" in c
    assert "[Phenology].GrainFilling.Target.FixedValue = 660.0" in c
    assert "[Grain].MaximumGrainsPerCob.PotentialMaximumGrainsPerCob.FixedValue = 500" in c and c[-1] == ca.WATER_RESPONSE
    b = ca.commands("bean", {"flowering": 0.5, "maturity": 2.0}, 0.012)
    assert "[Phenology].Vegetative.Target.FixedValue = 260.0" in b and "[Phenology].Ripening.Target.FixedValue = 10.0" in b
    assert "[Leaf].AreaLargestLeaf.FixedValue = 0.012" in b


def test_bean_simulation_on_the_maize_template():
    vs = _varieties()
    v = vs["bean"]
    rows = ap.soil_layers(LAYERS, 200, 0.4)
    sim = ap.simulation("j1", "Mungbean", v["apsim"], "w00000.met", dt.date(2026, 8, 1), dt.date(2027, 3, 31), rows,
                        -2.21, 37.72, 975.0, dt.date(2026, 10, 29), 13.16, irrigate=False)
    json.dumps(ap.apsimx([sim]))
    zone = next(c for c in sim["Children"] if c["$type"].startswith("Models.Core.Zone,"))
    plants = [z for z in zone["Children"] if z["$type"].startswith("Models.PMF.Plant,")]
    assert len(plants) == 1 and plants[0]["Name"] == plants[0]["ResourceName"] == "Mungbean"
    assert [c["Name"] for c in plants[0]["Children"]] == ["Crystal_ce"]   # the calibrated cultivar
    soil = next(z for z in zone["Children"] if z["$type"].startswith("Models.Soils.Soil,"))
    phys = next(c for c in soil["Children"] if c["$type"].startswith("Models.Soils.Physical,"))
    assert phys["Children"][0]["Name"] == "MungbeanSoil"
    man = next(z for z in zone["Children"] if z["$type"].startswith("Models.Manager,"))
    p = {d["Key"]: d["Value"] for d in man["Parameters"]}
    assert p["Crop"] == "[Mungbean]" and p["RowSpacing"] == "500" and p["CultivarName"] == "Crystal_ce"
    rep = next(z for z in zone["Children"] if z["$type"].startswith("Models.Report,"))
    assert "[Mungbean].Phenology.Stage as Stage" in rep["VariableNames"]
    # the maize template itself is unchanged by the swap
    assert ap.template("Maize")["Children"][0]["Children"] is not None
    tz = [z for c in ap.template("Maize")["Children"] for z in c.get("Children", []) if z["$type"].startswith("Models.Core.Zone,")]
    assert any(z.get("Name") == "Maize" for z in tz[0]["Children"] if z["$type"].startswith("Models.PMF.Plant,"))


def test_mungbean_stages():
    d = pd.date_range("2026-10-01", "2027-01-31")
    plant = dt.date(2026, 10, 10)
    k0 = (pd.Timestamp(plant) - d[0]).days
    rows = [{"Date": x, "Stage": (1.0 if k < k0 else 3.0 + (k - k0 - 5) / 10 if k >= k0 + 5 else 2.0),
             "LAI": 1.0 if k >= k0 + 5 else 0.0, "Biomass": 300.0, "Grain": 150.0 if k >= k0 + 60 else 0.0,
             "Alive": int(k >= k0), "WD": 0.0, "WA": 0.0, "Irr": 0.0} for k, x in enumerate(d)]
    df = _report(rows)
    o = ap.outcome(df, plant, d[-1].date(), "Mungbean")
    assert o["anthesis"] == d[k0 + 15].date().isoformat()                 # StartFlowering, stage 4
    assert o["maturity"] == d[k0 + 75].date().isoformat() and o["status"] == "ok" and o["yield_t_ha"] == 1.5
    assert ap.outcome(df, plant, d[-1].date(), "Maize")["anthesis"] == d[k0 + 45].date().isoformat()   # stage 7


def _report(rows):
    return pd.DataFrame(rows, columns=["Date", "Stage", "LAI", "Biomass", "Grain", "Alive", "WD", "WA", "Irr"]).assign(
        Date=lambda d: pd.to_datetime(d.Date))


def test_outcomes_from_a_real_apsim_report():
    # APSIM 2026.12.8147 at KALRO Kiboko, observed Short Rains 2012 and 2019 (FAO onset sowing), its daily report
    df = pd.read_csv(REF / "apsim_kiboko_report.csv", parse_dates=["Date"])
    got = {}
    for (sim, plant), g in df.groupby(["sim", "planting"]):
        got[sim] = ap.outcome(g.reset_index(drop=True), dt.date.fromisoformat(plant), g.Date.iloc[-1].date())
    ok = got["maize_medium_2019"]
    assert ok["status"] == "ok" and 4 < ok["yield_t_ha"] < 9 and ok["biomass_t_ha"] > ok["yield_t_ha"]
    assert ok["emergence"] < ok["anthesis"] < ok["maturity"] == ok["harvest"]
    assert all(o["status"] in ("ok", "died", "failed_establishment", "too_late") for o in got.values())


def test_outcome_statuses_on_synthetic_reports():
    d = pd.date_range("2026-10-01", "2027-03-31")
    base = dict(Stage=1.0, LAI=0.0, Biomass=0.0, Grain=0.0, Alive=0, WD=0.0, WA=0.0, Irr=0.0)
    plant = dt.date(2026, 10, 10)

    def frame(fn):
        return _report([{**base, "Date": x, **fn(k, x)} for k, x in enumerate(d)])

    k0 = (pd.Timestamp(plant) - d[0]).days
    never = frame(lambda k, x: {"Alive": int(k >= k0), "Stage": 2.0 if k >= k0 else 1.0})       # never emerged
    o = ap.outcome(never, plant, d[-1].date())
    assert o["status"] == "failed_establishment" and o["harvest"] == "2026-10-25"
    withered = frame(lambda k, x: {"Alive": int(k >= k0), "Stage": 3.2 if k >= k0 + 5 else 2.0,
                                   "LAI": 0.02 if k0 + 5 <= k < k0 + 15 else 0.0})
    o = ap.outcome(withered, plant, d[-1].date())
    assert o["status"] == "failed_establishment" and o["harvest"] == (d[k0 + 15]).date().isoformat()
    late = frame(lambda k, x: {"Alive": int(k >= k0), "Stage": 3.5 + k / 100 if k >= k0 + 5 else 2.0,
                               "LAI": 2.0 if k >= k0 + 5 else 0.0, "Grain": 50.0 if k > 120 else 0.0})
    o = ap.outcome(late, plant, d[-1].date())
    assert o["status"] == "too_late" and o["yield_t_ha"] == 0.0 and o["harvest"] == d[-1].date().isoformat()
    died = frame(lambda k, x: {"Alive": int(k >= k0), "Stage": 3.5 + k / 100 if k >= k0 + 5 else 2.0,
                               "LAI": 1.5 if k0 + 5 <= k < 100 else 0.0, "Grain": 80.0 if 80 < k else 0.0})
    o = ap.outcome(died, plant, d[-1].date())
    assert o["status"] == "died" and o["yield_t_ha"] == 0.8 and o["harvest"] == d[100].date().isoformat()


def test_read_db_names_frames_and_errors(tmp_path):
    db = tmp_path / "b.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE _Simulations (ID INTEGER, Name TEXT, FolderName TEXT)")
    con.executemany("INSERT INTO _Simulations VALUES (?, ?, '')", [(1, "j0"), (2, "j1")])
    con.execute("CREATE TABLE Report (CheckpointID INTEGER, SimulationID INTEGER, Zone TEXT, Date TEXT, Stage REAL, "
                "LAI REAL, Biomass REAL, Grain REAL, Alive INTEGER, WD REAL, WA REAL, Irr REAL)")
    con.executemany("INSERT INTO Report VALUES (1, ?, 'Field', ?, 1, 0, 0, 0, 0, 0, 0, 0)",
                    [(1, "2026-08-02 00:00:00"), (1, "2026-08-01 00:00:00")])
    con.execute("CREATE TABLE _Messages (CheckpointID INTEGER, SimulationID INTEGER, ComponentName TEXT, Date TEXT, "
                "Message TEXT, MessageType INTEGER)")
    con.execute("INSERT INTO _Messages VALUES (1, 2, '.j1', '2026-08-01', 'ERROR in file: boom', 0)")
    con.execute("INSERT INTO _Messages VALUES (1, 1, 'Field', '2026-08-01', 'sown', 2)")
    con.commit()
    con.close()
    frames, errors = ap.read_db(db)
    assert list(frames) == ["j0"] and list(frames["j0"].Date.dt.day) == [1, 2]
    assert errors == {"j1": ["ERROR in file: boom"]}


def test_runner_prefers_a_native_install(tmp_path, monkeypatch):
    exe = tmp_path / "Models.exe"
    exe.write_text("")
    monkeypatch.setenv("APSIM_EXE", str(exe))
    monkeypatch.setattr(ap, "_RUNNER", {})
    assert ap.runner() == ("native", str(exe))
    monkeypatch.setattr(ap, "_RUNNER", {})


@pytest.mark.skipif(not ap.installed(), reason="APSIM is not available here (APSIM_EXE or the Docker image)")
def test_apsim_grows_maize_sorghum_and_bean(tmp_path, monkeypatch):
    monkeypatch.setattr(ap, "RUNS", tmp_path)
    vs = _varieties()
    dates = pd.date_range("2026-08-01", "2027-03-31")
    T = len(dates)
    rain = np.where((dates >= "2026-10-15") & (dates <= "2027-01-15") & (dates.day % 3 == 0), 12.0, 0.0)
    task = lambda v: dict(dates=dates.values, rain=rain[None], tmax=np.full((1, T), 29.0), tmin=np.full((1, T), 17.0),
                          rad=np.full((1, T), 21.0), vap=np.full((1, T), 16.0), wind2=np.full((1, T), 2.0),
                          et0=np.full((1, T), 4.5), source=np.zeros(T), planting=[dt.date(2026, 10, 16)], resow=[[]],
                          variety=v, kw=v["kw"], layers=LAYERS, initial_frac=0.3, lat=-2.21, lon=37.72, elev=975.0)
    res = ap.simulate_many([task(vs["maize_early"]), task(vs["sorghum"]), task(vs["bean"])], workers=1)
    for (m,) in res:
        assert m["status"] in ("ok", "died", "too_late", "failed_establishment"), m
        assert m["sowings"] == 1 and m["rain_mm"] > 0
    assert res[0][0]["status"] == "ok" and res[0][0]["yield_t_ha"] > 0.5
    bean = res[2][0]                                                      # the dry bean, as APSIM's Mungbean
    assert bean["status"] == "ok" and 0.2 < bean["yield_t_ha"] < 4 and bean["emergence"] < bean["anthesis"] < bean["maturity"]
    assert 55 <= (dt.date.fromisoformat(bean["maturity"]) - dt.date(2026, 10, 16)).days <= 90

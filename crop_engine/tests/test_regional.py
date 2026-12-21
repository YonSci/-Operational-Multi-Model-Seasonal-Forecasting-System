"""Regional projects (crop_engine/regional): the project files, the engine registry, the planner's jobs and the
aggregation of synthetic parts (normal statistics, hindcast scores per cell and county); no forecast data."""
import json

import numpy as np
import pandas as pd
import pytest

from crop_engine.regional import aggregate as A
from crop_engine.regional import engines as E
from crop_engine.regional import planner as PL
from crop_engine.regional import runner as R
from crop_engine.regional import spec as S

VK, RK = "maize_early", "fao-agricultural"


def test_the_shipped_projects_load():
    m = S.load("kenya_sr_maize")
    s = S.load("kenya_sr_sorghum")
    assert m.mapspam_crop == "maiz" and m.varieties == [VK] and m.rules == [RK] and m.units is None
    assert s.mapspam_crop == "sorg" and s.varieties == ["sorghum"] and s.reported["crop"] == "sorghum"
    assert m.years("normal") == list(range(1993, 2026)) and m.years("hindcast") == list(range(1993, 2026))
    assert m.digest() != s.digest()


def test_overrides_change_the_digest_but_not_the_output_folder_or_chunking(tmp_path):
    a = S.load("kenya_sr_maize", {"out": str(tmp_path / "a")})
    b = S.load("kenya_sr_maize", {"out": str(tmp_path / "b"), "chunk_cells": 7})
    c = S.load("kenya_sr_maize", {"units": ["eastern"]})
    assert a.digest() == b.digest() != c.digest() and b.chunk_cells == 7 and c.units == ["eastern"]
    d = S.load("kenya_sr_maize", {"years": (2000, 2003), "engines": ["aquacrop"]})
    assert d.years("hindcast") == [2000, 2001, 2002, 2003] and d.digest() == a.digest()   # parts are per year, engine
    assert S.load("kenya_sr_maize", {"normal_from": "simulate"}).digest() == a.digest()


def _raw(**kw):
    raw = {"name": "t", "region": {"country": "KE", "units": "all"}, "grid": {"crop_mask": {"crop": "maiz"}},
           "crops": [{"variety": VK}], "engines": ["aquacrop"], "season": {"sowing": [RK]}, "weather": {},
           "aggregation": {"units": "county", "weights": "crop_area"}}
    for k, v in kw.items():
        raw[k] = v
    return raw


@pytest.mark.parametrize("bad, msg", [
    (dict(region={"country": "ET"}), "only Kenya"),
    (dict(grid={"crop_mask": {"crop": "rice"}}), "crop_mask.crop"),
    (dict(grid={"crop_mask": {"technology": "irrigated"}}), "only rainfed"),
    (dict(crops=[{"variety": "teff"}]), "not in varieties.yaml"),
    (dict(engines=["stics"]), "unknown engine"),
    (dict(season={"sowing": ["rule9"]}), "sowing rule"),
])
def test_bad_projects_are_refused(bad, msg):
    with pytest.raises(ValueError, match=msg):
        S.load(_raw(**bad))


def test_engines_registry_takes_new_engines_by_name():
    assert E.get("dssat").needs_met and E.get("dssat").extra == {"potential": False}
    assert not E.get("aquacrop").needs_met
    e = E.get("my.pkg:simulate")
    assert e.simulate == "my.pkg:simulate" and e.needs_met
    E.register("apsim_test", E.Engine("apsim_test", "crop_engine.jobs.demo:echo", needs_met=True))
    try:
        assert E.get("apsim_test").function()(a=1) == {"a": 1}
        S.load(_raw(engines=["aquacrop", "apsim_test"]))
    finally:
        E.ENGINES.pop("apsim_test")


def _cells(out):
    cells = [{"id": f"c{k}", "cell_lat": -1.0 - 0.25 * k, "cell_lon": 37.0, "area_ha": 100.0 * (k + 1),
              "weights": {"X": 100.0 * (k + 1)} if k < 3 else {"X": 50.0, "Y": 50.0 * k}} for k in range(5)]
    out.mkdir(parents=True, exist_ok=True)
    (out / "cells.json").write_text(json.dumps(cells))
    return cells


def test_the_planner_chunks_cells_and_keys_every_job(tmp_path):
    p = S.load(_raw(), {"out": str(tmp_path), "chunk_cells": 2, "years": (2001, 2003)})
    _cells(tmp_path)
    js = PL.plan(p, "proj.yaml", ["normal", "hindcast"], {}, "q")
    prep, sims = js[0], js[1:]
    assert prep["kind"] == "regional.prepare" and prep["args"]["modes"] == ["normal", "hindcast"]
    normal = [j for j in sims if j["args"]["mode"] == "normal"]
    hind = [j for j in sims if j["args"]["mode"] == "hindcast"]
    assert len(normal) == 3 and len(hind) == 3 * 3                      # 5 cells in chunks of 2, x 3 years
    assert [c for j in normal for c in j["args"]["cells"]] == [f"c{k}" for k in range(5)]
    assert len({j["dedupe_key"] for j in js}) == len(js)
    assert prep["priority"] > normal[0]["priority"] > hind[0]["priority"]
    assert all(j["args"]["overrides"]["out"] == str(tmp_path) for j in js)


def _season(y):
    return {"status": "ok" if y > 0.5 else "failed_establishment", "yield_t_ha": float(y), "planting": "2001-10-20"}


def _write_part(p, mode, engine, year, chunk, cells):
    path = R.part_path(p.out, mode, engine, year, chunk)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"digest": p.digest(), "mode": mode, "engine": engine, "year": year, "cells": cells}))


def test_aggregation_of_normal_and_hindcast_parts(tmp_path):
    from crop_engine import run_outlook as ro
    p = S.load(_raw(weather={"normal_years": [1993, 2016], "hindcast": {"years": [1993, 2016]}}),
               {"out": str(tmp_path)})
    cells = _cells(tmp_path)
    years = p.years("normal")
    rng = np.random.default_rng(1)
    signal = {y: 1.0 + 3 * rng.random() for y in years}                # a season's quality, shared by the cells
    for y in years:
        _write_part(p, "normal", "aquacrop", y, 0,
                    {c["id"]: {VK: {RK: [_season(signal[y] * (1 + 0.1 * k))]}} for k, c in enumerate(cells)})
        # the hindcast: 10 members around the season's quality (skilful), every cell
        _write_part(p, "hindcast", "aquacrop", y, 0,
                    {c["id"]: {VK: {RK: [_season(signal[y] * (1 + 0.1 * k) + rng.normal(0, 0.3)) for _ in range(10)]}}
                     for k, c in enumerate(cells)})
    _, vs = ro.load_varieties([VK])
    b = A.normal(p, "aquacrop", vs)
    assert set(b["cells"]) == {c["id"] for c in cells} and b["config_hash"] == p.digest()
    c0 = b["cells"]["c0"][VK][RK]
    assert len(c0["years"]) == len(years) and c0["t33"] < c0["t67"]
    assert json.loads((tmp_path / "normal_aquacrop.json").read_text())["years"] == years
    reported = {"X": {y: signal[y] * 0.5 for y in years}}               # county yields that follow the seasons
    rows = A.hindcast(p, "aquacrop", vs, b["cells"], reported)
    by = {r["county"]: r for r in rows}
    assert set(by) == {"X", "Y"} and by["X"]["n_cells"] == 5 and by["Y"]["n_cells"] == 2
    assert by["X"]["vs_normal_spearman"] > 0.8 and by["X"]["r_normal_reported"] == 1.0
    assert by["X"]["r_forecast_reported"] > 0.8 and by["Y"]["n_reported"] == 0
    h = json.loads((tmp_path / "hindcast_aquacrop.json").read_text())
    assert h["cells"]["c0"][VK][RK]["scores"]["spearman"] > 0.8


def test_parts_of_another_configuration_are_ignored(tmp_path):
    p = S.load(_raw(), {"out": str(tmp_path)})
    q = S.load(_raw(), {"out": str(tmp_path), "units": ["Machakos"]})
    _write_part(q, "normal", "aquacrop", 2001, 0, {"c0": {VK: {RK: [_season(2.0)]}}})
    assert A.load_parts(p, "normal", "aquacrop") == {} and A.load_parts(q, "normal", "aquacrop")


def _stored_weather(p, mode, year, n_cells=2, M=3, T=243, met=True):
    """A synthetic prepare.py output: cells.json, soils.pkl and one year's npz."""
    import pickle
    import datetime as dt
    from crop_engine.regional import prepare as P
    cells = _cells(p.out)[:n_cells]
    (p.out / "cells.json").write_text(json.dumps(cells))
    (p.out / "soils.pkl").write_bytes(pickle.dumps({c["id"]: [f"layers of {c['id']}"] for c in cells}))
    dates = [dt.date(year, 8, 1) + dt.timedelta(days=k) for k in range(T)]
    n = 1 if mode == "normal" else M
    a = np.ones((n, n_cells, T), np.float32)
    arrays = dict(rain=a * 2, tmax=a * 30, tmin=a * 18, et0=a * 5, source=np.zeros(T, np.int8),
                  dates=np.array([str(d) for d in dates]), frac=np.array([0.2, 0.4][:n_cells]))
    if mode == "normal":
        arrays[f"plant_{RK}"] = np.array(["2001-10-20", ""][:n_cells])
    else:
        arrays[f"onset_{RK}"] = np.array([[275.0, np.nan][:n_cells]] * M, np.float32)      # 2 Oct, none
    if met:
        arrays.update(rad=a * 20, vap=a * 15, wind2=a * 2, elev=np.array([1000.0, 1200.0][:n_cells]))
    P._atomic_npz(p.out / "weather" / mode / f"{year}.npz", **arrays)
    P._atomic_text(p.out / "weather" / mode / "config.json", json.dumps({"digest": p.digest(), "mode": mode}))
    return cells


@pytest.mark.parametrize("mode", ["normal", "hindcast"])
def test_tasks_from_the_stored_weather(tmp_path, mode):
    from crop_engine import run_outlook as ro
    p = S.load(_raw(), {"out": str(tmp_path)})
    _stored_weather(p, mode, 2001)
    _, vs = ro.load_varieties([VK])
    ts, keys = R.tasks(p, mode, 2001, E.get("dssat"), ["c0", "c1", "gone"], vs)
    assert keys == [("c0", VK, RK), ("c1", VK, RK)]                     # a cell prepare left out is skipped
    t0, t1 = ts
    assert t0["layers"] == ["layers of c0"] and t0["initial_frac"] == 0.2 and t0["kw"] == vs[VK]["kw"]
    assert t0["rain"].shape == (1 if mode == "normal" else 3, 243) and t0["elev"] == 1000.0
    assert t0["potential"] is False and ("water_balance" in t0) == (mode == "normal")       # as grid.py's DSSAT tasks
    import datetime as dt
    if mode == "normal":
        assert t0["planting"] == [dt.date(2001, 10, 20)] and t1["planting"] == [None]
    else:
        assert t0["planting"] == [dt.date(2001, 10, 2)] * 3 and t1["planting"] == [None] * 3
    a, _ = R.tasks(p, mode, 2001, E.get("aquacrop"), ["c0"], vs)
    assert "rad" not in a[0] and "potential" not in a[0]


def test_a_simulation_job_waits_for_its_weather(tmp_path):
    p = S.load(_raw(), {"out": str(tmp_path)})
    with pytest.raises(R.NotReady):
        R.simulate(_raw(), "hindcast", "aquacrop", [2001], 0, ["c0"], out=str(tmp_path))

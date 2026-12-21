"""The sub-seasonal validation's scores and verdicts (scripts/s2s_skill.py, scripts/validate_s2s.py) and the verdicts
carried into the forecast-run and crop-outlook metadata, on synthetic data (no forecast data needed)."""
import json

import numpy as np
import pytest

from crop_engine import config as C  # noqa: F401  (puts scripts/ on the path)
import s2s_skill as sk  # noqa: E402


# -- tercile categories and RPS -------------------------------------------------------------------------------------
def test_categories_put_ties_at_the_lower_tercile_into_below_normal():
    assert sk.categories([0.0, 1.0, 2.0, 3.0], 1.0, 2.0).tolist() == [0, 0, 1, 2]
    assert sk.categories([np.nan], 1.0, 2.0).tolist() == [-1]


def test_rps_is_zero_for_a_certain_correct_forecast_and_known_for_climatology():
    p = np.array([[0.0], [0.0], [1.0]])
    assert sk.rps(p, np.array([2]))[0] == 0
    assert sk.rps(p, np.array([0]))[0] == pytest.approx(2.0)          # cumulative (0, 0) against (1, 1)
    clim = np.full((3, 1), 1 / 3)
    assert sk.rps(clim, np.array([1]))[0] == pytest.approx((1 / 3) ** 2 + (1 / 3) ** 2)


def test_tercile_probs_count_members():
    ens = np.array([0.0, 1.0, 5.0, 10.0])[:, None]
    p = sk.tercile_probs(ens, 1.0, 5.0)
    assert p[:, 0].tolist() == [0.5, 0.25, 0.25]


# -- CRPS ---------------------------------------------------------------------------------------------------------
def _crps_brute(x, y, fair):
    m = len(x)
    t1 = np.mean(np.abs(x - y))
    pairs = np.abs(x[:, None] - x[None, :]).sum()
    return t1 - pairs / (2 * m * (m - 1) if fair else 2 * m * m)


def test_crps_ensemble_matches_the_pairwise_formula():
    rng = np.random.default_rng(1)
    x, y = rng.gamma(1.0, 5.0, size=(9, 4)), rng.gamma(1.0, 5.0, size=4)
    for fair in (True, False):
        got = sk.crps_ensemble(x, y, fair=fair)
        assert got == pytest.approx([_crps_brute(x[:, j], y[j], fair) for j in range(4)])


def test_crps_of_one_member_is_the_absolute_error():
    assert sk.crps_ensemble(np.array([[3.0, 1.0]]), np.array([1.0, 4.0])).tolist() == [2.0, 3.0]


def test_fair_crps_of_two_members_bracketing_the_observation():
    assert sk.crps_ensemble(np.array([0.0, 2.0]), 1.0) == pytest.approx(0.0)
    assert sk.crps_ensemble(np.array([0.0, 2.0]), 1.0, fair=False) == pytest.approx(0.5)


# -- ROC and reliability ----------------------------------------------------------------------------------------------
def test_roc_from_level_counts_equals_the_rank_statistic():
    rng = np.random.default_rng(2)
    ev = rng.random(500) < 0.3
    p = np.clip(np.round((0.3 + 0.3 * (ev - 0.3) + rng.normal(0, 0.25, 500)) * 10) / 10, 0, 1)
    assert sk.roc_from_hist(sk.level_hist(p, ev)) == pytest.approx(sk.roc_auc(p, ev))
    assert sk.roc_auc(ev.astype(float), ev) == 1.0
    assert sk.roc_auc(1 - ev.astype(float), ev) == 0.0
    assert sk.roc_auc(np.full(500, 0.4), ev) == 0.5
    assert np.isnan(sk.roc_auc(np.ones(3), np.zeros(3, bool)))


def test_reliability_slope_is_one_for_reliable_and_below_one_for_overconfident_forecasts():
    rng = np.random.default_rng(3)
    p = rng.integers(0, 11, 20000) / 10
    ev = rng.random(20000) < p
    assert sk.reliability_from_hist(sk.level_hist(p, ev))["slope"] == pytest.approx(1.0, abs=0.05)
    ev_flat = rng.random(20000) < 0.5 + 0.3 * (p - 0.5)                # outcomes vary less than the forecasts say
    assert sk.reliability_from_hist(sk.level_hist(p, ev_flat))["slope"] == pytest.approx(0.3, abs=0.05)


# -- bootstrap and verdicts -------------------------------------------------------------------------------------------
def _units(n_years, signal, seed=0, n_cells=40, n_mem=10):
    """Synthetic hindcast: each year a field of weekly totals; the members see `signal` of the truth."""
    rng = np.random.default_rng(seed)
    units = []
    for _ in range(n_years):
        z = rng.normal(size=n_cells)
        obs = np.exp(1 + 0.6 * z) * 8
        ens = np.exp(1 + 0.6 * (signal * z + np.sqrt(1 - signal ** 2) * rng.normal(size=(n_mem, n_cells)))) * 8
        # a long climatology, so the tercile edges carry no sampling error the (synthetic, perfectly calibrated)
        # members could exploit
        clim = np.exp(1 + 0.6 * rng.normal(size=(400, n_cells))) * 8
        t33, t67 = sk.tercile_edges(clim)
        cat = sk.categories(obs, t33, t67)
        p, pc = sk.tercile_probs(ens, t33, t67), sk.clim_probs(clim, t33, t67)
        units.append(sk.unit_stats(sk.rps(p, cat), sk.rps(pc, cat), sk.crps_ensemble(ens, obs), sk.crps_ensemble(clim, obs),
                                   p[0], p[2], cat, fmean=[ens.mean()], omean=[obs.mean()]))
    return units


def test_an_informative_forecast_is_skilful_and_a_random_one_is_not():
    good = sk.bootstrap(_units(20, 0.8), n_boot=300)
    assert good["rpss"]["lo"] > 0 and good["crpss"]["lo"] > 0
    assert good["roc_an"]["lo"] > 0.5 and good["roc_bn"]["lo"] > 0.5
    assert good["rpss"]["lo"] <= good["rpss"]["value"] <= good["rpss"]["hi"]
    assert sk.verdict(good["rpss"], 20) == "skilful"
    bad = sk.bootstrap(_units(20, 0.0, seed=5), n_boot=300)
    assert sk.verdict(bad["rpss"], 20) == "not skilful"
    assert bad["roc_an"]["lo"] < 0.5 < bad["roc_an"]["hi"]


def test_few_seasons_give_insufficient_sample_whatever_the_score():
    good = sk.bootstrap(_units(5, 0.9), n_boot=200)
    assert sk.verdict(good["rpss"], 5) == "insufficient sample"
    assert sk.verdict(good["rpss"], 1) == "insufficient sample"
    assert sk.verdict(None, 20) == "insufficient sample"


def test_worse_than_climatology_only_when_the_whole_interval_is_below_zero():
    assert sk.worse_than_climatology({"value": -0.2, "lo": -0.3, "hi": -0.1})
    assert not sk.worse_than_climatology({"value": -0.05, "lo": -0.2, "hi": 0.1})


def test_bootstrap_resamples_whole_units():
    # one unit carries all the skill: resampling units (not samples) must give a wide interval
    u = _units(16, 0.0, seed=7)
    u[0] = _units(1, 0.99, seed=8, n_cells=4000)[0]
    b = sk.bootstrap(u, n_boot=400)
    assert b["crpss"]["hi"] - b["crpss"]["lo"] > 0.1


def test_correlation_from_sums_equals_numpy():
    rng = np.random.default_rng(4)
    f, o = rng.normal(size=30), rng.normal(size=30)
    s = sk.unit_stats(np.zeros(1), np.ones(1), np.zeros(1), np.ones(1), np.zeros(1), np.zeros(1), np.zeros(1, int),
                      fmean=f, omean=o)
    assert sk.SCORES["corr"](s) == pytest.approx(np.corrcoef(f, o)[0, 1])


def test_skilful_leads_counts_the_unbroken_run_from_week_one():
    row = lambda w, lo: {"week": w, "n_years": 20, "scores": {"rpss": {"value": lo + 0.05, "lo": lo, "hi": lo + 0.1}}}  # noqa: E731
    good, run = sk.skilful_leads([row(1, 0.1), row(2, 0.02), row(3, -0.05), row(4, 0.01)])
    assert good == [1, 2, 4] and run == 2
    assert sk.skilful_leads([row(1, -0.1), row(2, 0.1)]) == ([2], 0)


# -- the harness's verdict assembly and the readers ------------------------------------------------------------------
def _row(week, lo, n=20):
    return {"week": week, "window": str(week), "n_years": n, "scores": {"rpss": {"value": lo + 0.02, "lo": lo, "hi": lo + 0.1}}}


def _res(bc, ens=None, prov=None):
    cfg = {"bc": {"ond": bc}}
    if ens is not None:
        cfg["ens"] = {"ond": ens}
    if prov is not None:
        cfg["prov"] = {"ond": prov}
    return {"reforecast": {"years": [2006, 2025], "n_years": 20, "dates": ["2026-10-01"] * 7, "configs": cfg}}


def test_source_verdicts_judge_each_week_in_the_configuration_the_run_uses_there():
    import validate_s2s as vs
    bc = [_row(1, 0.2), _row(2, 0.05), _row(3, 0.01), _row(4, -0.02)]
    # ENS days 1-15 with the reforecast mapping ("ens"): weeks 1-2 judged on it, the provisional mapping only kept
    res = _res(bc, ens=[_row(1, 0.1), _row(2, -0.01)], prov=[_row(1, -0.1), _row(2, -0.1)])
    v = vs.source_verdicts(res)
    e = v["s2s-ecmwf"]
    assert e["skill_weeks"] == [1, 3] and e["status"] == "partly verified (proxy)"    # week 4 not skilful
    assert e["ens_correction"] == "reforecast" and e["skilful_weeks_ens"] == [1] and e["skilful_weeks_provisional"] == []
    assert "weeks 1 and 3" in e["label"] and "not for week 2 (ECMWF ENS with its reforecast bias correction)" in e["label"]
    m = v["mr-ecmwf_ens_median"]
    assert m["skill_weeks"] == [1] and m["status"] == "partly verified (proxy)" and "not for week 2" in m["label"]
    assert v["s2s-gefs"]["status"] == "experimental" and v["mr-gfs_global"]["status"] == "experimental"
    # every week skilful in the configuration the run uses: verified (a proxy where ENS's weeks rest on the reforecasts)
    v = vs.source_verdicts(_res([_row(w, 0.05) for w in (1, 2, 3, 4)], ens=[_row(1, 0.1), _row(2, 0.1)]))
    assert v["s2s-ecmwf"]["status"] == "verified (proxy)" and v["mr-ecmwf_ens_median"]["status"] == "verified (proxy)"
    assert v["s2s-ecmwf"]["label"].endswith("judged on the extended-range reforecasts).")
    # results made before the "ens" configuration: ENS judged on the provisional mapping, as it was then corrected
    v = vs.source_verdicts(_res(bc, prov=[_row(1, -0.1), _row(2, -0.01)]))
    e = v["s2s-ecmwf"]
    assert e["skill_weeks"] == [3] and e["status"] == "partly verified" and e["ens_correction"] == "provisional"
    assert "(ECMWF ENS with its provisional bias correction)" in e["label"]
    assert v["mr-ecmwf_ens_median"]["status"] == "experimental"
    assert vs._weeks_text([1, 2, 3]) == "weeks 1-3" and vs._weeks_text([3]) == "week 3"


def test_source_verdicts_carry_the_variants_of_runs_corrected_provisionally():
    import validate_s2s as vs
    res = _res([_row(1, 0.1), _row(2, 0.1), _row(3, 0.02), _row(4, -0.05)], ens=[_row(1, 0.1), _row(2, 0.1)],
               prov=[_row(1, -0.1), _row(2, -0.05)])
    v = vs.source_verdicts(res)
    e, m = v["s2s-ecmwf"], v["mr-ecmwf_ens_median"]
    assert e["skill_weeks"] == [1, 2, 3] and e["status"] == "partly verified (proxy)"
    assert e["label"].startswith("Rain skill shown in past seasons for weeks 1-3")
    var = e["variants"]
    assert var["ens_provisional"]["skill_weeks"] == [3] and var["ens_provisional"]["status"] == "partly verified"
    assert var["ext_provisional"]["skill_weeks"] == [1, 2] and "not tested" in var["ext_provisional"]["label"]
    assert var["provisional"]["status"] == "experimental" and var["provisional"]["skill_weeks"] == []
    assert m["status"] == "verified (proxy)" and m["variants"]["provisional"]["status"] == "experimental"
    for x in [*v.values(), *var.values(), *m["variants"].values()]:     # the labels go into the .jsx pages' data
        assert x["label"].isascii()
    # each run gets the variant of its own correction (its bias_correction text, forecast_runs metadata)
    d = {"doc": "S2S_VALIDATION.md", "sources": v}
    new = ("ENS: reforecast (ECMWF extended-range reforecasts by lead, ENS at their 1.5 deg grid points; 2 model-version "
           "dates within 7 days); extended range: reforecast (7 reforecast model-version dates on disk)")
    old = ("ENS: provisional (SEAS5 October-start quantile mapping for the same valid day); extended range: reforecast "
           "(7 reforecast model-version dates on disk)")
    late = ("ENS: provisional (SEAS5 October-start quantile mapping for the same valid day; no reforecasts near the run "
            "date); extended range: provisional (7 reforecast model-version dates on disk)")
    assert sk.run_verification(d, "s2s-ecmwf", new)["skill_weeks"] == [1, 2, 3]
    assert sk.run_verification(d, "s2s-ecmwf", old)["skill_weeks"] == [3]
    assert sk.run_verification(d, "s2s-ecmwf", late)["status"] == "experimental"
    assert sk.run_verification(d, "s2s-ecmwf")["skill_weeks"] == [1, 2, 3]
    assert sk.run_verification(d, "mr-ecmwf_ens_median", "provisional (SEAS5 October-start quantile mapping)")["status"] == "experimental"
    assert sk.run_verification(d, "mr-ecmwf_ens_median", "reforecast (ECMWF extended-range ...)")["status"] == "verified (proxy)"
    assert sk.bc_variant("s2s-gefs", "provisional (SEAS5 ...)") is None
    assert set(sk.run_verification(d, "s2s-ecmwf", old)) == {"status", "skill_weeks", "label", "doc"}


def test_crop_verdict_rules():
    import validate_s2s as vs
    s = lambda v, lo, hi: {"value": v, "lo": lo, "hi": hi}  # noqa: E731
    cell = {"n_years": 20, "forecast": {"spearman": s(0.6, 0.3, 0.8), "failure_bss": s(0.2, -0.1, 0.4)},
            "diff": {"spearman": s(0.3, 0.05, 0.5), "failure_bss": s(0.1, -0.1, 0.3)}}
    assert vs.crop_verdict(cell) == "adds skill"
    cell["diff"]["spearman"] = s(0.1, -0.1, 0.3)
    assert vs.crop_verdict(cell) == "skilful, no added skill shown"
    cell["forecast"]["spearman"] = s(0.1, -0.2, 0.4)
    assert vs.crop_verdict(cell) == "no skill shown"
    assert vs.crop_verdict({**cell, "n_years": 10}) == "insufficient sample"


def test_crop_scores_match_the_hindcast_definitions():
    import validate_s2s as vs
    obs = np.array([0.0, 2.0, 3.0, 0.1, 5.0, 4.0])
    fc = np.array([[0, 0.05, 0.1], [2, 2, 3], [3, 3, 2], [0, 0.1, 0.2], [5, 6, 4], [4, 4, 5]], float)
    s = vs.crop_scores(fc, obs, 0.5)
    assert s["failure_auc"] == 1.0 and s["spearman"] == pytest.approx(1.0)
    assert s["failure_bss"] > 0.5


def test_verdict_readers_are_safe_without_the_file(tmp_path):
    assert sk.load_verdicts(tmp_path / "missing.json") == {}
    (tmp_path / "bad.json").write_text("{not json", encoding="utf-8")
    assert sk.load_verdicts(tmp_path / "bad.json") == {}
    p = tmp_path / "v.json"
    p.write_text(json.dumps({"doc": "S2S_VALIDATION.md", "sources": {"s2s-ecmwf": {"status": "verified", "skill_weeks": 2,
                                                                                  "label": "x", "evidence": "y"}}}))
    d = sk.load_verdicts(p)
    assert sk.run_verification(d, "s2s-ecmwf") == {"status": "verified", "skill_weeks": 2, "label": "x",
                                                   "doc": "S2S_VALIDATION.md"}
    assert sk.run_verification(d, "s2s-gefs") is None and sk.run_verification({}, "s2s-ecmwf") is None


STATUSES = ("verified", "partly verified", "verified (proxy)", "partly verified (proxy)", "experimental")


def test_committed_verdicts_are_ascii_and_well_formed():
    from pathlib import Path
    p = Path(sk.__file__).resolve().parent.parent / "config" / "s2s_verification.json"
    if not p.exists():
        pytest.skip("no committed verdicts")
    raw = p.read_bytes()
    assert all(b < 128 for b in raw)
    d = json.loads(raw)
    for s, v in d["sources"].items():
        assert v["status"] in STATUSES and v["label"]
        for x in (v.get("variants") or {}).values():
            assert x["status"] in STATUSES and x["label"]


def test_crop_skill_json_carries_the_verdicts_and_works_without_them(tmp_path, monkeypatch):
    from crop_engine import dashboard
    monkeypatch.setattr(C, "OUT", tmp_path)
    monkeypatch.setattr(C, "DASHBOARD_OUT", tmp_path / "crop")
    (tmp_path / "crop").mkdir()
    (tmp_path / "verification").mkdir()
    sc = {"n_years": 20, "spearman": 0.5, "failure_auc": 0.7, "failure_bss": 0.2}
    (tmp_path / "verification" / "hindcast_s2s.json").write_text(json.dumps(
        {"years": [2006, 2025], "inits": ["10-01"], "created": "x", "config_hash": "h",
         "sites": {"s1": {"sorghum": {"10-01": {"forecast": sc, "reference": sc}}}}}))
    monkeypatch.setattr(sk, "load_verdicts", lambda path=None: {})
    assert dashboard.write_skill("h", log=lambda m: None)
    d = json.loads((tmp_path / "crop" / "skill.json").read_text())
    assert "verdicts" not in d["s2s"] and d["s2s"]["sites"]["s1"]["sorghum"]["10-01"]["forecast"]["r"] == 0.5
    monkeypatch.setattr(sk, "load_verdicts", lambda path=None: {
        "doc": "S2S_VALIDATION.md", "crop": {"s2s-ecmwf": {"s1": {"sorghum": {"10-01": "adds skill"}}}}})
    dashboard.write_skill("h", log=lambda m: None)
    d = json.loads((tmp_path / "crop" / "skill.json").read_text())
    assert d["s2s"]["verdicts"] == {"s1": {"sorghum": {"10-01": "adds skill"}}}
    assert dashboard._run_verification(sk.load_verdicts(), "s2s-ecmwf") is None


def test_a_forecast_that_does_not_vary_ranks_nothing():
    import validate_s2s as vs
    assert vs.spearman([1, 1, 1, 1], [1, 2, 3, 4]) == 0.0
    assert np.isnan(vs.spearman([1, 2, 3, 4], [0, 0, 0, 0]))


# -- the blend: ECMWF ENS days 1-15 with the reforecast mapping (blend_subseasonal.Blender) ---------------------------
def _blender(tmp_path, run, refc_date):
    """A Blender on a 2 x 2 cell grid around (0, 37.5) without data on disk: CHIRPS U(1, 20) mm every day, the
    reforecasts of refc_date exactly twice the CHIRPS of their valid day (so their mapping halves the rain), an ENS run
    started on `run` whose rain rises to the north-east, an extended-range run the day before."""
    import datetime as dt
    import xarray as xr
    import blend_subseasonal as bs
    b = object.__new__(bs.Blender)
    b.lat, b.lon = np.array([-0.125, 0.125]), np.array([37.375, 37.625])
    b.lm = np.ones((2, 2), bool)
    b.year, b.win0, b.last, b.lead0 = 2026, dt.date(2026, 9, 1), dt.date(2026, 12, 31), dt.date(2026, 10, 1)
    b.obs_end = run - dt.timedelta(days=1)
    b.seas = np.ones((bs.N_MEMBERS, 122, 2, 2), np.float32)
    b.raw, b.qm = None, {}
    b.bc_used, b.ens_bc_used = {"reforecast": 0, "provisional": 0}, {"reforecast": 0, "provisional": 0}
    rng = np.random.default_rng(0)
    days = [dt.date(y, 9, 1) + dt.timedelta(days=k) for y in range(2006, 2026) for k in range(122)]
    b.c_idx = {d: i for i, d in enumerate(days)}
    b.c_val = np.repeat(rng.uniform(1, 20, len(days)).astype(np.float32)[:, None, None], 2, 1).repeat(2, 2)
    hy = np.arange(2006, 2026)
    v = np.empty((len(hy), 3, 46, 2, 2), np.float32)
    for i, y in enumerate(hy):
        start = dt.date(int(y), refc_date.month, refc_date.day)
        for L in range(46):
            v[i, :, L] = 2 * b.c_val[b.c_idx[start + dt.timedelta(days=L)]]
    b.refc = {refc_date: (hy, v)}
    b.refc_grid = (np.array([1.5, 0.0, -1.5]), np.array([36.0, 37.5, 39.0]))
    calls = []
    b.correct = lambda field, d: (calls.append(d), np.full_like(field, -1.0))[1]       # provisional: marks its days
    b.need = lambda last_day: None                                    # (the SEAS5 hindcasts it would load)
    elat, elon = np.arange(-0.875, 0.9, 0.25), np.arange(36.875, 38.2, 0.25)
    t = [run + dt.timedelta(days=k) for k in range(15)]
    f = 6 + 4 * (elat[:, None] + 0.875) + 2 * (elon[None] - 36.875)                  # mm/day, 6 to 17
    ens = xr.DataArray(np.broadcast_to(f, (30, 15, *f.shape)).astype(np.float32), dims=("member", "time", "lat", "lon"),
                       coords={"member": np.arange(1, 31), "time": [np.datetime64(d) for d in t], "lat": elat, "lon": elon})
    ens_path = tmp_path / f"ens_tp_{run:%Y%m%d}00_kenya.nc"
    ens.to_dataset(name="precip").to_netcdf(ens_path)
    ext_init = run - dt.timedelta(days=1)
    xt = [ext_init + dt.timedelta(days=k) for k in range(46)]
    glat, glon = b.refc_grid
    ext = xr.DataArray(np.full((101, 46, 3, 3), 8.0, np.float32), dims=("member", "time", "lat", "lon"),
                       coords={"member": np.arange(101), "time": [np.datetime64(d) for d in xt], "lat": glat, "lon": glon})
    ext_path = tmp_path / f"ext_tp_{ext_init:%Y%m%d}_kenya.nc"
    ext.to_dataset(name="precip").to_netcdf(ext_path)
    b.ext_by_init = {ext_init: str(ext_path)}
    at_point = 6 + 4 * 0.875 + 2 * (37.5 - 36.875)            # ENS at the 1.5 deg point (0, 37.5), bilinear: 10.75
    return b, ens_path, ext_path, calls, at_point, f


def test_ens_days_get_the_reforecast_mapping_at_the_reforecasts_grid_points(tmp_path):
    import datetime as dt
    run = dt.date(2026, 11, 3)
    b, ens_path, ext_path, calls, at_point, f = _blender(tmp_path, run, dt.date(2026, 11, 1))
    for method in ("ens_only", "ecmwf"):
        out = b.ens_only(ens_path) if method == "ens_only" else b.ecmwf(str(ens_path), str(ext_path))
        P, info = out[0], out[1]
        ens = P[:, b.day(run):b.day(run) + 15]
        assert not calls                                                  # never the provisional mapping
        assert info["ens_days_bc"] == {"reforecast": 15, "provisional": 0}
        assert info["bias_correction"].startswith("ENS: reforecast" if method == "ecmwf" else "reforecast")
        # every 0.25 deg cell takes ENS at its nearest 1.5 deg point (not its own 0.25 deg value), halved
        np.testing.assert_allclose(ens, at_point / 2, rtol=0.03)
        assert np.ptp(f) > 5                                              # the 0.25 deg field itself varies
    assert out[2]["bias_correction"] == "ENS reforecast; extended range reforecast"


def test_ens_days_fall_back_to_the_provisional_mapping_without_reforecasts_near_the_run(tmp_path, capsys):
    import datetime as dt
    run = dt.date(2026, 12, 5)                                            # 34 days after the only reforecast date
    b, ens_path, ext_path, calls, _, f = _blender(tmp_path, run, dt.date(2026, 11, 1))
    P, info = b.ens_only(ens_path)[:2]
    assert len(calls) == len(b.season_days([run + dt.timedelta(days=k) for k in range(15)]))
    assert info["ens_days_bc"]["reforecast"] == 0 and info["bias_correction"].startswith("provisional")
    assert (P[:, b.day(run)] == -1).all()
    assert "corrected provisionally" in capsys.readouterr().out


def test_an_ens_run_that_reaches_the_seasons_end_needs_no_extended_range(tmp_path):
    """From mid-December ENS's 15 days reach 31 Dec: the run is ENS alone, nothing of the extended range is joined
    (it raised IndexError on the empty extended-range segment from the 17 Dec 2026 run on)."""
    import datetime as dt
    run = dt.date(2026, 12, 17)                                           # ENS 17-31 Dec
    b, ens_path, ext_path, calls, at_point, _ = _blender(tmp_path, run, dt.date(2026, 11, 1))
    # a reforecast date on the run date, its 46 leads into January: CHIRPS to the end of February, twice it
    days = [dt.date(y, 9, 1) + dt.timedelta(days=k) for y in range(2006, 2026) for k in range(181)]
    b.c_idx = {d: i for i, d in enumerate(days)}
    b.c_val = np.repeat(np.random.default_rng(1).uniform(1, 20, len(days)).astype(np.float32)[:, None, None], 2, 1).repeat(2, 2)
    hy = np.arange(2006, 2026)
    v = np.stack([[2 * b.c_val[b.c_idx[dt.date(int(y), 12, 17) + dt.timedelta(days=L)]] for L in range(46)] for y in hy])
    b.refc = {run: (hy, np.repeat(v[:, None], 3, 1))}
    P, info, weather, segs = b.ecmwf(str(ens_path), str(ext_path))
    assert info["ens_days"] == ["2026-12-17", "2026-12-31"] and info["seasonal_from"] == "2027-01-01"
    assert info["ext_run"] is None and info["ext_days"] is None and info["ext_members"] is None
    assert weather["ext_run"] == "" and weather["ext_days"] == ""
    assert [s["kind"] for s in segs] == ["obs", "ens"]
    np.testing.assert_allclose(P[:, b.day(run):], at_point / 2, rtol=0.05)   # ENS, reforecast-mapped, to 31 Dec
    assert not calls and info["ens_days_bc"] == {"reforecast": 15, "provisional": 0}
    assert sk.bc_variant("s2s-ecmwf", info["bias_correction"]) is None    # the reforecast verdict still applies
    # the crop engine takes no extended-range temperature from such a run (SEAS5 stands)
    from crop_engine.data.weather import Inputs
    w = object.__new__(Inputs)
    w.sites = []
    t, note = w.s2s_temperature("s2s-ecmwf", info)
    assert t is None and "season's end" in note


def test_to_points_takes_the_value_at_the_coarse_points():
    import xarray as xr
    import blend_subseasonal as bs
    lat, lon = np.arange(-0.875, 0.9, 0.25), np.arange(36.875, 38.2, 0.25)
    da = xr.DataArray(lat[:, None] * 10 + lon[None], dims=("lat", "lon"), coords={"lat": lat, "lon": lon})
    c = bs.to_points(da, np.array([1.5, 0.0, -1.5]), np.array([36.0, 37.5, 39.0]))
    assert float(c.sel(lat=0.0, lon=37.5)) == pytest.approx(37.5)                      # the mean of the four around
    assert float(c.sel(lat=1.5, lon=37.5)) == pytest.approx(8.75 + 37.5, abs=0.13)     # within half a cell: nearest
    assert np.isnan(float(c.sel(lat=1.5, lon=39.0))) and np.isnan(float(c.sel(lat=-1.5, lon=36.0)))   # further out


def test_forecast_runs_rebuild_runs_made_with_another_bias_correction():
    import forecast_runs as fr
    assert fr.bc_scheme("s2s-ecmwf") != fr.DEFAULT_BC_SCHEME and fr.bc_scheme("mr-ecmwf_ens_median") != fr.DEFAULT_BC_SCHEME
    assert not fr.same_bc_scheme({"obs_end": "2026-11-30"}, "s2s-ecmwf")             # built before: ENS provisional
    assert fr.same_bc_scheme({"bc_scheme": fr.bc_scheme("s2s-ecmwf")}, "s2s-ecmwf")
    assert fr.same_bc_scheme({}, "s2s-gefs") and fr.same_bc_scheme({}, "mr-gfs_global")   # unchanged sources
    assert fr.same_bc_scheme({}, "seasonal")


def test_crop_runs_made_before_the_change_get_the_provisional_variant():
    from crop_engine import dashboard
    assert sk.bc_variant("s2s-ecmwf", dashboard._run_bias_correction({"source": "s2s-ecmwf"})) == "ens_provisional"
    assert sk.bc_variant("mr-ecmwf_ens_median", dashboard._run_bias_correction({})) == "provisional"
    new = {"bc_scheme": "ens-reforecast-1", "bias_correction": "ENS: reforecast (...); extended range: reforecast (...)"}
    assert sk.bc_variant("s2s-ecmwf", dashboard._run_bias_correction(new)) is None

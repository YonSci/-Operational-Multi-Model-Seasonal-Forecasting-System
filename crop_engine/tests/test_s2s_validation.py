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


def test_source_verdicts_judge_each_week_in_the_configuration_the_run_uses_there():
    import validate_s2s as vs
    res = {"reforecast": {"years": [2006, 2025], "n_years": 20, "dates": ["2026-10-01"] * 7,
                          "configs": {"bc": {"ond": [_row(1, 0.2), _row(2, 0.05), _row(3, 0.01), _row(4, -0.02)]},
                                      "prov": {"ond": [_row(1, 0.1), _row(2, -0.01)]}}}}
    v = vs.source_verdicts(res)
    e = v["s2s-ecmwf"]
    assert e["skill_weeks"] == [1, 3] and e["status"] == "verified"           # week 2 is ENS: judged on "prov"
    assert "weeks 1 and 3" in e["label"] and "not for week 2 (ECMWF ENS" in e["label"]
    assert v["mr-ecmwf_ens_median"]["skill_weeks"] == [1] and v["mr-ecmwf_ens_median"]["status"] == "verified (proxy)"
    assert v["s2s-gefs"]["status"] == "experimental" and v["mr-gfs_global"]["status"] == "experimental"
    for x in v.values():                                                # the labels go into the .jsx pages' data
        assert x["label"].isascii()
    res["reforecast"]["configs"]["prov"]["ond"] = [_row(1, -0.1), _row(2, -0.01)]
    e = vs.source_verdicts(res)["s2s-ecmwf"]
    assert e["skill_weeks"] == [3] and e["status"] == "partly verified"
    assert vs.source_verdicts(res)["mr-ecmwf_ens_median"]["status"] == "experimental"
    assert vs._weeks_text([1, 2, 3]) == "weeks 1-3" and vs._weeks_text([3]) == "week 3"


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


def test_committed_verdicts_are_ascii_and_well_formed():
    from pathlib import Path
    p = Path(sk.__file__).resolve().parent.parent / "config" / "s2s_verification.json"
    if not p.exists():
        pytest.skip("no committed verdicts")
    raw = p.read_bytes()
    assert all(b < 128 for b in raw)
    d = json.loads(raw)
    for s, v in d["sources"].items():
        assert v["status"] in ("verified", "partly verified", "verified (proxy)", "experimental") and v["label"]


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

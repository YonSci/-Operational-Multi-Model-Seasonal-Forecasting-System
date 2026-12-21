"""
s2s_skill.py
------------
Scores and verdict rules of the sub-seasonal / medium-range validation (scripts/validate_s2s.py, S2S_VALIDATION.md).
numpy only, so the unit tests (crop_engine/tests/test_s2s_validation.py) run without data.

Every score is built from per-unit sums ("sufficient statistics"), so the bootstrap resamples whole units (hindcast
years, or real-time valid weeks) with replacement and recomputes the score from the resampled sums: the samples of
one unit (its grid cells, start dates and members) stay together, which keeps their spatial correlation out of the
confidence interval.

  tercile_edges, tercile_probs, categories       tercile categories (below normal <= t33 < normal <= t67 < above)
  rps                                            ranked probability score of tercile probabilities
  crps_ensemble                                  CRPS of an ensemble ("fair" by default: independent of its size)
  roc_from_hist, reliability_from_hist           ROC area and reliability from counts per probability level
  unit_stats -> bootstrap                        per-unit sums -> score with a percentile confidence interval
  verdict                                        the verdict rule (VERDICT_RULES)
"""
import numpy as np

N_LEVELS = 11                       # probability levels kept for ROC / reliability: 0, 0.1, ..., 1 (10-member ensembles)
MIN_YEARS = 15                      # independent seasons needed for a verdict other than "insufficient sample"
CI_LEVEL = 0.90                     # two-sided confidence interval of the bootstrap (5th and 95th percentiles)
VERDICT_RULES = (
    f"skilful: the lower bound of the {int(CI_LEVEL * 100)}% bootstrap confidence interval of the score (RPSS, CRPSS) is "
    f"above 0, from at least {MIN_YEARS} independent seasons; not skilful: the interval includes or lies below 0 (worse "
    f"than climatology when its upper bound is below 0); insufficient sample: fewer than {MIN_YEARS} seasons "
    "(every real-time result: one season)")


# -- tercile categories -------------------------------------------------------------------------------------------
def tercile_edges(clim, axis=0):
    """Lower and upper tercile of a climatological sample along axis (NaN ignored)."""
    q = np.nanquantile(np.asarray(clim, float), [1 / 3, 2 / 3], axis=axis)
    return q[0], q[1]


def categories(x, t33, t67):
    """0 below normal (x <= t33), 1 normal, 2 above normal (x > t67); -1 where x or the edges are missing."""
    x = np.asarray(x, float)
    c = np.where(x <= t33, 0, np.where(x > t67, 2, 1))
    return np.where(np.isfinite(x) & np.isfinite(t33) & np.isfinite(t67), c, -1)


def tercile_probs(ens, t33, t67, axis=0):
    """Fraction of the members in each tercile -> (3, ...) along a new first axis."""
    ens = np.asarray(ens, float)
    bn = (ens <= t33).mean(axis=axis)
    an = (ens > t67).mean(axis=axis)
    return np.stack([bn, 1 - bn - an, an])


def clim_probs(clim, t33, t67, axis=0):
    """The climatological sample's own category frequencies (not exactly 1/3 where values tie, e.g. dry weeks)."""
    return tercile_probs(clim, t33, t67, axis=axis)


def rps(p, cat):
    """Ranked probability score of tercile probabilities p (3, ...) for the observed category cat (...)."""
    p = np.asarray(p, float)
    o = np.stack([cat == k for k in range(3)]).astype(float)
    cp, co = np.cumsum(p, axis=0), np.cumsum(o, axis=0)
    return ((cp[:2] - co[:2]) ** 2).sum(axis=0)


# -- CRPS ---------------------------------------------------------------------------------------------------------
def crps_ensemble(ens, obs, axis=0, fair=True):
    """CRPS of an ensemble (members along axis) against obs: E|X - y| - 1/2 E|X - X'|. fair: the second term over the
    m(m-1) distinct pairs (Ferro 2014), so a score does not depend on the ensemble size. A one-member ensemble (a
    deterministic forecast) gives |x - y|."""
    x = np.moveaxis(np.asarray(ens, float), axis, 0)
    y = np.asarray(obs, float)
    m = x.shape[0]
    t1 = np.abs(x - y[None]).mean(axis=0)
    if m == 1:
        return t1
    xs = np.sort(x, axis=0)                               # sum_ij |xi - xj| = 2 sum_k (2k - m - 1) x_(k)
    k = np.arange(1, m + 1).reshape((m,) + (1,) * (x.ndim - 1))
    pair_sum = 2 * ((2 * k - m - 1) * xs).sum(axis=0)
    t2 = pair_sum / (2 * m * (m - 1)) if fair else pair_sum / (2 * m * m)
    return t1 - t2


# -- ROC and reliability from counts per probability level ------------------------------------------------------
def prob_level(p, n_levels=N_LEVELS):
    """Index of the nearest of n_levels equally spaced probability levels."""
    return np.clip(np.rint(np.asarray(p, float) * (n_levels - 1)), 0, n_levels - 1).astype(int)


def level_hist(p, event, n_levels=N_LEVELS):
    """(2, n_levels): counts of non-events and events at each probability level."""
    lv = prob_level(p, n_levels).ravel()
    ev = np.asarray(event, bool).ravel()
    return np.stack([np.bincount(lv[~ev], minlength=n_levels), np.bincount(lv[ev], minlength=n_levels)]).astype(float)


def roc_from_hist(h):
    """ROC area (trapezoid over the levels, = the Mann-Whitney statistic with ties at half) of a level histogram."""
    neg, pos = np.asarray(h, float)
    if pos.sum() == 0 or neg.sum() == 0:
        return np.nan
    # P(p_event > p_nonevent) + 1/2 P(equal)
    neg_below = np.cumsum(neg) - neg                       # non-events at a lower level
    return float((pos * (neg_below + 0.5 * neg)).sum() / (pos.sum() * neg.sum()))


def roc_auc(p, event):
    """ROC area of probabilities p for binary events (exact, ties counted half)."""
    p, ev = np.asarray(p, float).ravel(), np.asarray(event, bool).ravel()
    n1, n0 = ev.sum(), (~ev).sum()
    if n1 == 0 or n0 == 0:
        return np.nan
    order = np.argsort(p, kind="mergesort")
    ranks = np.empty(len(p))
    ps = p[order]
    i = 0
    while i < len(ps):                                     # average ranks of ties
        j = i
        while j + 1 < len(ps) and ps[j + 1] == ps[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return float((ranks[ev].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def reliability_from_hist(h):
    """Per probability level: forecast probability, observed frequency (NaN where no forecast), count; and the
    reliability slope (weighted least squares of observed frequency on forecast probability; 1 = reliable, < 1
    overconfident)."""
    neg, pos = np.asarray(h, float)
    n = neg + pos
    lv = np.linspace(0, 1, len(n))
    with np.errstate(invalid="ignore", divide="ignore"):
        freq = np.where(n > 0, pos / n, np.nan)
    ok = n > 0
    slope = np.nan
    if ok.sum() >= 2:
        w = n[ok]
        xm, ym = np.average(lv[ok], weights=w), np.average(freq[ok], weights=w)
        sxx = np.sum(w * (lv[ok] - xm) ** 2)
        if sxx > 0:
            slope = float(np.sum(w * (lv[ok] - xm) * (freq[ok] - ym)) / sxx)
    return {"prob": lv.round(2).tolist(), "obs_freq": [None if not np.isfinite(f) else round(float(f), 3) for f in freq],
            "count": n.astype(int).tolist(), "slope": None if not np.isfinite(slope) else round(slope, 3)}


# -- per-unit statistics and the bootstrap ----------------------------------------------------------------------
def unit_stats(rps_fc, rps_cl, crps_fc, crps_cl, p_bn, p_an, cat, fmean=None, omean=None, n_levels=N_LEVELS):
    """Sufficient statistics of one unit (one hindcast year, or one real-time week) from its samples (any shape,
    flattened; samples where cat < 0 or a score is NaN are left out of that score)."""
    cat = np.asarray(cat).ravel()
    ok = cat >= 0
    r_f, r_c = np.asarray(rps_fc, float).ravel(), np.asarray(rps_cl, float).ravel()
    okr = ok & np.isfinite(r_f) & np.isfinite(r_c)
    c_f, c_c = np.asarray(crps_fc, float).ravel(), np.asarray(crps_cl, float).ravel()
    okc = np.isfinite(c_f) & np.isfinite(c_c)
    pb, pa = np.asarray(p_bn, float).ravel(), np.asarray(p_an, float).ravel()
    okp = ok & np.isfinite(pb) & np.isfinite(pa)
    s = {"n_rps": float(okr.sum()), "rps_fc": float(r_f[okr].sum()), "rps_cl": float(r_c[okr].sum()),
         "n_crps": float(okc.sum()), "crps_fc": float(c_f[okc].sum()), "crps_cl": float(c_c[okc].sum()),
         "roc_bn": level_hist(pb[okp], cat[okp] == 0, n_levels), "roc_an": level_hist(pa[okp], cat[okp] == 2, n_levels)}
    if fmean is not None:
        f, o = np.asarray(fmean, float).ravel(), np.asarray(omean, float).ravel()
        k = np.isfinite(f) & np.isfinite(o)
        f, o = f[k], o[k]
        s["corr"] = np.array([len(f), f.sum(), o.sum(), (f * f).sum(), (o * o).sum(), (f * o).sum()], float)
    return s


def _pearson_from_sums(c):
    n, sf, so, sff, soo, sfo = c
    if n < 3:
        return np.nan
    vf, vo = sff - sf * sf / n, soo - so * so / n
    if vf <= 0 or vo <= 0:
        return np.nan
    return float((sfo - sf * so / n) / np.sqrt(vf * vo))


SCORES = {
    "rpss": lambda S: 1 - S["rps_fc"] / S["rps_cl"] if S["rps_cl"] > 0 else np.nan,
    "crpss": lambda S: 1 - S["crps_fc"] / S["crps_cl"] if S["crps_cl"] > 0 else np.nan,
    "roc_bn": lambda S: roc_from_hist(S["roc_bn"]),
    "roc_an": lambda S: roc_from_hist(S["roc_an"]),
    "corr": lambda S: _pearson_from_sums(S["corr"]) if "corr" in S else np.nan,
}


def _sum(units, idx):
    keys = units[0].keys()
    return {k: sum(units[i][k] for i in idx) for k in keys}


def bootstrap(units, n_boot=1000, seed=0, level=CI_LEVEL, scores=SCORES):
    """units: list of unit_stats dicts. -> {score: {"value", "lo", "hi"}} with the percentile interval of the
    scores recomputed from n_boot resamples of the units (with replacement)."""
    if not units:
        return {k: {"value": None, "lo": None, "hi": None} for k in scores}
    tot = _sum(units, range(len(units)))
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, len(units), size=(n_boot, len(units)))
    # stack each statistic over units once, so a resample is an index sum
    stk = {k: np.stack([np.asarray(u[k], float) for u in units]) for k in tot}
    boot = {k: [] for k in scores}
    for d in draws:
        cnt = np.bincount(d, minlength=len(units)).astype(float)
        S = {k: np.tensordot(cnt, v, axes=(0, 0)) for k, v in stk.items()}
        for k, f in scores.items():
            boot[k].append(f(S))
    a = (1 - level) / 2
    out = {}
    for k, f in scores.items():
        v = f(tot)
        b = np.asarray(boot[k], float)
        b = b[np.isfinite(b)]
        out[k] = {"value": None if not np.isfinite(v) else round(float(v), 3),
                  "lo": round(float(np.quantile(b, a)), 3) if len(b) and np.isfinite(v) else None,
                  "hi": round(float(np.quantile(b, 1 - a)), 3) if len(b) and np.isfinite(v) else None}
    return out


def verdict(score, n_years, min_years=MIN_YEARS):
    """The verdict of one score {"value", "lo", "hi"} from n_years independent seasons (VERDICT_RULES)."""
    if n_years < min_years or score is None or score.get("value") is None or score.get("lo") is None:
        return "insufficient sample"
    if score["lo"] > 0:
        return "skilful"
    return "not skilful"


def worse_than_climatology(score):
    return bool(score and score.get("hi") is not None and score["hi"] < 0)


def skilful_leads(rows, key="rpss", min_years=MIN_YEARS):
    """The lead weeks (rows: [{"week": k, "scores": {...}, "n_years": n}]) with a skilful verdict on key, in order,
    and the last week of the unbroken run of skilful weeks from week 1 (0 when week 1 is not skilful)."""
    good = [r["week"] for r in rows if verdict(r["scores"].get(key), r["n_years"], min_years) == "skilful"]
    run = 0
    for r in sorted(rows, key=lambda r: r["week"]):
        if r["week"] == run + 1 and r["week"] in good:
            run += 1
        elif r["week"] > run:
            break
    return good, run


# -- the committed verdicts the dashboard reads (validate_s2s.py --summary) -----------------------------------------
def load_verdicts(path=None):
    """config/s2s_verification.json (validate_s2s.py --summary): {"doc", "sources": {source: {...}}, "crop": {...}},
    or {} when it is absent or unreadable, so every reader keeps working without it."""
    import json
    from pathlib import Path
    p = Path(path) if path else Path(__file__).resolve().parent.parent / "config" / "s2s_verification.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def bc_variant(source, bias_correction):
    """Which of a source's verdict variants fits a run, from the run's bias_correction text (forecast_runs metadata):
    None for the correction the verdict is for (ENS and extended range with the reforecasts), "ens_provisional" /
    "ext_provisional" / "provisional" when those days fell back to the provisional SEAS5 mapping (no reforecast
    model-version date near the run date; every ENS run built before Dec 2026)."""
    t = (bias_correction or "").lower()
    if not t:
        return None
    if source == "s2s-ecmwf":
        ens, _, ext = t.partition("extended range")
        ens_p, ext_p = "provisional" in ens, "provisional" in ext
        return "provisional" if ens_p and ext_p else "ens_provisional" if ens_p else "ext_provisional" if ext_p else None
    if source == "mr-ecmwf_ens_median":
        return "provisional" if t.startswith("provisional") else None
    return None


def run_verification(verdicts, source, bias_correction=None):
    """The compact verification block of one forecast run's metadata (status, lead weeks of rain with skill shown,
    one-line label, the document), or None when the source has no verdict. bias_correction: the run's own (its
    metadata), so a run whose days fell back to the provisional mapping gets that variant's verdict (bc_variant)."""
    v = ((verdicts or {}).get("sources") or {}).get(source)
    if not v:
        return None
    var = (v.get("variants") or {}).get(bc_variant(source, bias_correction))
    if var:
        v = {**v, **var}
    return {"status": v.get("status"), "skill_weeks": v.get("skill_weeks", 0), "label": v.get("label"),
            "doc": verdicts.get("doc")}

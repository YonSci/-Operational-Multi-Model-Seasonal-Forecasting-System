"""
Regional crop projects (CRAFT-style): a project file → the cells' weather → the engines on chunks of cells, on the job
queue → county tables, hindcast scores and a grid.json (CROP_ENGINE.md, *Regional projects*).

  python -m crop_engine.regional run kenya_sr_maize --mode hindcast --n 2          # normal + hindcast, scored
  python -m crop_engine.regional run kenya_sr_maize --mode hindcast --units eastern --years 2010 2016 --n 2
  python -m crop_engine.regional run kenya_sr_sorghum --mode outlook --n 2         # normal + outlook → grid.json
  python -m crop_engine.regional plan kenya_sr_maize --mode hindcast               # the jobs, without queueing them
  python -m crop_engine.regional submit kenya_sr_maize --mode hindcast --db Q      # queue them for workers elsewhere
  python -m crop_engine.regional aggregate kenya_sr_maize --mode hindcast          # the outputs from the parts so far

The queue: --db, else <out>/../queue.db (outputs/regional/queue.db of this checkout). Data are read from
CROP_ENGINE_BASE (or this checkout); everything is written under the project's out folder (outputs/regional/<name>,
or --out), DSSAT's run folders included (CROP_ENGINE_DSSAT_RUNS, set to <out>/dssat_runs unless given), so the daily
update's caches and outputs are never touched.
"""
import argparse
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

from crop_engine.regional import spec as S


def log(m):
    print(f"[{dt.datetime.now():%H:%M:%S}] regional: {m}", flush=True)


def _modes(mode):
    """The modes a run needs: the normal is the reference of the hindcast and the outlook."""
    return ["normal"] if mode == "normal" else ["normal", mode]


def _setup(a):
    overrides = {k: v for k, v in (("units", a.units), ("engines", a.engines), ("out", a.out),
                                   ("chunk_cells", a.chunk_cells), ("min_ha", a.min_ha),
                                   ("normal_from", a.normal_from)) if v}
    if a.years:
        overrides["years"] = list(a.years)
    project = S.resolve_path(a.project).resolve()
    p = S.load(project, overrides)
    os.environ.setdefault("CROP_ENGINE_DSSAT_RUNS", str(p.out / "dssat_runs"))
    for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(k, "1")
    p.out.mkdir(parents=True, exist_ok=True)
    (p.out / "project.json").write_text(json.dumps({"project": str(project), "overrides": overrides,
                                                    "digest": p.digest(), "raw": p.raw}, indent=1, default=str),
                                        encoding="utf-8")
    return project, p, overrides


def _db(a, p):
    return Path(a.db) if a.db else p.out.parent / "queue.db"


def _years(a, p):
    y = {}
    if a.normal_years:
        y["normal"] = list(range(a.normal_years[0], a.normal_years[1] + 1))
    return y


def _tag(mode, p):
    if mode != "outlook":
        return ""
    return f":{dt.date.today()}"                                         # the outlook is new work every day


def aggregate(p, mode, years=None):
    from crop_engine.regional import aggregate as A
    from crop_engine.regional import engines as E
    from crop_engine.regional import runner as R
    t0 = time.time()
    if years and years.get("normal"):
        p.normal_years = (years["normal"][0], years["normal"][-1])
    benches, vbe, nrows, hrows = {}, {}, [], []
    reported = A.reported_yields(p) if mode in ("normal", "hindcast") else {}
    for e in p.engines:
        vs = R.varieties_for(p, E.get(e))
        if not vs:
            log(f"{e}: no variety of the project (DSSAT not installed?): left out")
            continue
        vbe[e] = vs
        b = A.normal(p, e, vs)
        if b is None:
            log(f"{e}: no normal parts")
            continue
        benches[e] = b
        nrows += A.verify_normal(p, e, b, vs)
        if mode == "hindcast":
            hrows += A.hindcast(p, e, vs, b["cells"], reported)
    import pandas as pd
    if nrows:
        pd.DataFrame(nrows).to_csv(p.out / "counties_normal.csv", index=False)
        log("the normal against the reported county yields (grid.verify):")
        A.table([r for r in nrows if r.get("r_rank") is not None],
                ["county", "engine", "n_years", "r_rank", "r_detrended"], log)
    if hrows:
        pd.DataFrame(hrows).to_csv(p.out / "counties_hindcast.csv", index=False)
        log("the hindcast per county (vs_normal: against the same cells' observed-weather crop; "
            "reported: HarvestStat):")
        A.table(hrows, ["county", "engine", "n_years", "vs_normal_spearman", "vs_normal_rpss", "vs_normal_failure_auc",
                        "n_reported", "r_forecast_reported", "r_normal_reported"], log)
    if mode == "outlook":
        pub = A.outlook(p, benches, vbe)
        for c in pub["counties"]:
            log(f"  {c['name']:14s} {c['pct_normal']}% of normal, below {c['p_below_normal']}, above "
                f"{c['p_above_normal']}")
    log(f"aggregated in {time.time() - t0:.0f} s → {p.out}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m crop_engine.regional", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["run", "plan", "submit", "aggregate"])
    ap.add_argument("project", help="a project file, or a name of crop_engine/regional/projects")
    ap.add_argument("--mode", choices=S.MODES, default="hindcast")
    ap.add_argument("--years", nargs=2, type=int, help="hindcast years (default the project's)")
    ap.add_argument("--normal-years", nargs=2, type=int, help="normal years (default the project's; a test only: the "
                                                                "terciles and scores need them all)")
    ap.add_argument("--units", nargs="+", help="county names, 'eastern' or 'all' (default the project's)")
    ap.add_argument("--engines", nargs="+", help="default the project's")
    ap.add_argument("--min-ha", type=float)
    ap.add_argument("--chunk-cells", type=int)
    ap.add_argument("--out", help="the project's output folder (default the project's)")
    ap.add_argument("--db", help="the job queue (default <out>/../queue.db)")
    ap.add_argument("--n", type=int, default=2, help="simulation jobs at a time")
    ap.add_argument("--lease", type=float, default=300.0)
    ap.add_argument("--no-aggregate", action="store_true")
    ap.add_argument("--normal-from", choices=["simulate", "operational"],
                    help="the normal: simulated (the projects' default) or grid.py's own where its configuration hash "
                         "is today's (prepare.operational_normal)")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    project, p, overrides = _setup(a)
    modes = _modes(a.mode)
    years = _years(a, p)
    if a.cmd == "aggregate":
        aggregate(p, a.mode, years)
        return 0
    from crop_engine import jobs
    from crop_engine.regional import planner as PL
    queue = p.name
    tag = _tag(a.mode, p)
    if a.cmd == "plan":
        js = PL.plan(p, project, modes, overrides, queue, years, tag)
        kinds = {}
        for j in js:
            k = f"{j['kind']} {j['args'].get('mode', '')} {j['args'].get('engine', '')}".strip()
            kinds[k] = kinds.get(k, 0) + 1
        for k, n in kinds.items():
            log(f"{n:5d} {k}")
        return 0
    b = jobs.open_backend(_db(a, p))
    if a.cmd == "submit":
        got = b.submit(PL.plan(p, project, modes, overrides, queue, years, tag))
        log(f"queued {sum(1 for _, s in got if s != 'duplicate')} of {len(got)} jobs on {_db(a, p)} (queue {queue}); "
            f"workers: python -m crop_engine.jobs --db {_db(a, p)} worker --queue {queue} --n 2")
        return 0
    t0 = time.time()
    log(f"{p.name}: {', '.join(modes)}; queue {_db(a, p)}; out {p.out}")
    # kinds: this one-slot worker runs the weather job only; without it, on a resumed run (simulations of the earlier
    # run still queued) it would go on through the whole queue one job at a time
    res = jobs.run_batch([PL.prepare_job(p, project, modes, overrides, queue, years, tag)], n=1, backend=b,
                         queue=queue, lease_s=a.lease, kinds=["regional.prepare"])
    bad = [j for j in res.values() if j["state"] != "done"]
    if bad:
        log(f"the weather was not prepared: {(bad[0]['error'] or '').strip().splitlines()[-1:]}")
        return 1
    log(f"weather prepared ({time.time() - t0:.0f} s)")
    t1 = time.time()
    sims = []
    for m in modes:
        sims += PL.simulate_jobs(p, project, m, overrides, queue, years.get(m), tag)
    res = jobs.run_batch(sims, n=a.n, backend=b, queue=queue, lease_s=a.lease)
    left = [j for j in res.values() if j["state"] in jobs.ACTIVE]
    if left:                                                             # stopped (a stop request): resume later
        log(f"stopped: {len(res) - len(left)}/{len(res)} simulation jobs finished, {len(left)} left in the queue; "
            f"run the same command again to go on ({time.time() - t1:.0f} s)")
        return 2
    bad = [j for j in res.values() if j["state"] != "done"]
    n = sum((j["result"] or {}).get("seasons", 0) for j in res.values())
    log(f"{len(res) - len(bad)}/{len(res)} simulation jobs done, {n} member seasons simulated in "
        f"{time.time() - t1:.0f} s ({a.n} at a time)")
    if bad:
        for j in bad[:5]:
            log(f"  job {j['id']}: {j['state']}: {(j['error'] or '').strip().splitlines()[-1:]}")
    if not a.no_aggregate:
        aggregate(p, a.mode, years)
    log(f"total {time.time() - t0:.0f} s")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

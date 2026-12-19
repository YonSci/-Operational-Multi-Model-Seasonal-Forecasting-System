"""
A project → jobs on the queue (crop_engine/jobs):

  regional.prepare   one job: the weather of the cells for the modes asked (prepare.py; ~1.3 GB, a few minutes)
  regional.simulate  engine x chunk of cells (chunk_cells) x year (normal: all years in one job per chunk), the
                     priority falling from normal to hindcast so the normal (the reference) is done first

Each job has a dedupe key from the project's digest (what the simulations depend on), the mode, engine, chunk and
year(s): the same work is not queued twice, and a job already done is not run again. A simulation job submitted
before its weather is ready fails (NotReady) and is retried after its backoff, so a batch can be submitted at once
to workers elsewhere; `run` (the CLI) runs the prepare job first instead.
"""
import json

from crop_engine.jobs import job

PRIORITY = {"prepare": 100, "normal": 20, "outlook": 15, "hindcast": 10}
TIMEOUT_S = {"prepare": 3600, "simulate": 4 * 3600}


def cell_ids(p):
    """The cells of the project: those prepare kept (cells.json), else the crop mask's (grid.crop_cells; a cell the
    prepare step leaves out is skipped by its job)."""
    f = p.out / "cells.json"
    if f.exists():
        return [c["id"] for c in json.loads(f.read_text(encoding="utf-8"))]
    from crop_engine import grid as G
    return list(G.crop_cells(p.units, p.min_ha, crop=p.mapspam_crop).id)


def chunks(ids, size):
    return [ids[k:k + size] for k in range(0, len(ids), size)]


def _args(p, project, overrides):
    return {"project": str(project), "overrides": {**overrides, "out": str(p.out)}}


def prepare_job(p, project, modes, overrides, queue, years=None, tag=""):
    years = years or {}
    span = {m: years.get(m) or ([p.years(m)[0], p.years(m)[-1]] if m != "outlook" else "run") for m in modes}
    key = f"{p.name}:{p.digest()}:prepare:{json.dumps(span, sort_keys=True)}{tag}"
    return job("regional.prepare", {**_args(p, project, overrides), "modes": list(modes), "years": years},
               queue=queue, priority=PRIORITY["prepare"], dedupe_key=key, timeout_s=TIMEOUT_S["prepare"],
               max_attempts=2, backoff_s=60)


def simulate_jobs(p, project, mode, overrides, queue, years=None, tag=""):
    """The simulation jobs of a mode (years: default the project's; the outlook: its run)."""
    from crop_engine.regional import engines as E
    from crop_engine.regional import runner as R
    ids = cell_ids(p)
    years = list(years or p.years(mode)) if mode != "outlook" else ["run"]
    out = []
    for e in p.engines:
        if not R.varieties_for(p, E.get(e)):                             # e.g. DSSAT not installed
            continue
        for k, cells in enumerate(chunks(ids, p.chunk_cells)):
            groups = [years] if mode == "normal" else [[y] for y in years]
            for ys in groups:
                yk = f"{ys[0]}-{ys[-1]}" if len(ys) > 1 else str(ys[0])
                out.append(job("regional.simulate",
                               {**_args(p, project, overrides), "mode": mode, "engine": e, "years": ys, "chunk": k,
                                "cells": cells},
                               queue=queue, priority=PRIORITY[mode], timeout_s=TIMEOUT_S["simulate"],
                               dedupe_key=f"{p.name}:{p.digest()}:{mode}:{e}:{k}:{yk}:{len(cells)}{tag}",
                               max_attempts=6, backoff_s=30))
    return out


def plan(p, project, modes, overrides, queue, years=None, tag=""):
    """[prepare job] + the simulation jobs of every mode. years: {mode: [years]}."""
    years = years or {}
    jobs = [prepare_job(p, project, modes, overrides, queue, {m: years[m] for m in years if m in modes}, tag)]
    for m in modes:
        jobs += simulate_jobs(p, project, m, overrides, queue, years.get(m), tag)
    return jobs

"""
A persistent job queue for the crop engine's long runs (crop_engine/jobs; CROP_ENGINE.md, *Job queue*).

  backend.py   the store's interface and SQLite in WAL mode, the default (outputs/jobs/queue.db, or CROP_JOBS_DB /
               --db PATH)
  pg.py        a shared PostgreSQL store, for workers on several machines (--db postgresql://..., CROP_JOBS_DSN)
  worker.py    workers: n jobs at a time, each in a child process under its wall-clock limit (crop_engine/proc.py)
  registry.py  job kinds: names → functions ("package.module:function")
  child.py     one attempt of one job
  __main__.py  the CLI: worker, submit, status, list, show, retry, cancel, purge, stop, run

Not used by the daily update (crop_engine.run_all still runs its steps itself); for hindcasts and regional runs that
take hours and should survive a stopped laptop or be shared between machines.
"""
import time

from crop_engine.jobs.backend import ACTIVE, STATES, TERMINAL, open_backend  # noqa: F401


def job(kind, args=None, **kw):
    """A job description for submit(): kind, args and optionally queue, priority, dedupe_key, max_attempts,
    backoff_s, timeout_s, not_before."""
    from crop_engine.jobs import registry
    registry.target(kind)                                                # an unknown kind fails here, not in a worker
    return {"kind": kind, "args": args or {}, **kw}


def submit(jobs, db=None, backend=None):
    """Queue the jobs → [(id, "new" | "duplicate" | "requeued")]."""
    b = backend or open_backend(db)
    return b.submit(list(jobs))


def wait(ids, db=None, backend=None, poll_s=5.0, timeout_s=None, log=None):
    """Wait until every job of ids has finished (done, failed or cancelled) → {id: job}."""
    b = backend or open_backend(db)
    t0, last = time.time(), None
    while True:
        jobs = {j["id"]: j for j in b.list(ids=list(ids), limit=None)}
        left = [i for i in ids if jobs.get(i, {}).get("state") in ACTIVE]
        if log and len(left) != last:
            log(f"{len(ids) - len(left)}/{len(ids)} jobs finished")
            last = len(left)
        if not left:
            return jobs
        if timeout_s is not None and time.time() - t0 > timeout_s:
            return jobs
        time.sleep(poll_s)


def run_batch(jobs, n=2, db=None, backend=None, queue=None, log=None, **worker_kw):
    """Submit the jobs, run a worker with n slots on their queue until none is queued or running, and return
    {id: job} of the batch (jobs already done are not run again: their dedupe keys). If the worker is stopped (a stop
    request, Ctrl+C), it returns at once: the jobs not run are still queued."""
    from crop_engine.jobs.worker import Worker
    b = backend or open_backend(db)
    got = b.submit(list(jobs))
    ids = [i for i, _ in got]
    queues = [queue] if queue else sorted({j.get("queue", "default") for j in jobs}) or None
    w = Worker(b, n=n, queues=queues, exit_when_empty=True, **({"log": log} if log else {}), **worker_kw)
    w.run()
    if w.stopped:                                                        # a stop request: the rest stays queued
        return wait(ids, backend=b, timeout_s=0)
    return wait(ids, backend=b, poll_s=1.0, log=log)

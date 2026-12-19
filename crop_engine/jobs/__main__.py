"""
The job queue's command line (crop_engine/jobs; CROP_ENGINE.md, *Job queue*).

  python -m crop_engine.jobs [--db PATH] worker --n 2 [--queue Q] [--kinds K ...] [--lease 120] [--exit-when-empty]
  python -m crop_engine.jobs submit demo.sleep --args '{"seconds": 2}' [--priority 5] [--dedupe KEY] [--timeout 600]
  python -m crop_engine.jobs submit --file jobs.jsonl          # one job per line: {"kind": ..., "args": {...}, ...}
  python -m crop_engine.jobs status                            # counts per queue and kind, running jobs, workers
  python -m crop_engine.jobs list [--state failed] [--kind K] [--limit 50]
  python -m crop_engine.jobs show ID
  python -m crop_engine.jobs retry ID ... | --failed           # back to the queue, attempts reset
  python -m crop_engine.jobs cancel ID ... | --queued [--running]
  python -m crop_engine.jobs purge [--days 7] [--states done cancelled failed]
  python -m crop_engine.jobs stop                              # the running workers finish their jobs and exit
  python -m crop_engine.jobs run --file jobs.jsonl --n 2       # submit a batch, work it off, print the outcome

The store: --db PATH (SQLite) or --db postgresql://user@host:5432/dbname (PostgreSQL: workers on several machines;
crop_engine/jobs/pg.py), or --dsn with any libpq connection string; else CROP_JOBS_DSN, else CROP_JOBS_DB (a path or
a URL), else outputs/jobs/queue.db of the checkout whose code runs (with CROP_ENGINE_BASE set too: a worktree's queue
stays in the worktree). Keep a PostgreSQL password out of the URL (PGPASSWORD or a pgpass file): the CLI never
prints it, but a command line is visible to the machine's other users.
"""
import argparse
import datetime as dt
import json
import shutil
import sys
import time
from pathlib import Path

from crop_engine.jobs import backend as B


def _t(x):
    return dt.datetime.fromtimestamp(x).strftime("%m-%d %H:%M:%S") if x else ""


def _dur(j):
    if not j.get("started_at"):
        return ""
    end = j.get("finished_at") if j["state"] != "running" else time.time()
    return f"{(end or time.time()) - j['started_at']:.1f}s"


def _read_jobs(path, defaults):
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append({**defaults, **json.loads(line)})
    return out


def table(jobs, out=print):
    out(f"{'id':>6} {'state':9} {'kind':26} {'att':>5} {'prio':>4} {'host/worker':24} {'started':15} {'time':>8}  "
        f"result / error")
    for j in jobs:
        tail = (j["error"] or "").strip().splitlines()[-1][:60] if j["state"] in ("failed", "queued") and j["error"] \
            else json.dumps(j["result"])[:60] if j["result"] is not None else ""
        out(f"{j['id']:>6} {j['state']:9} {j['kind'][:26]:26} {j['attempts']:>2}/{j['max_attempts']:<2} "
            f"{j['priority']:>4} {(j['worker'] or '')[:24]:24} {_t(j['started_at']):15} {_dur(j):>8}  {tail}")


def status(b, queues=None, out=print):
    counts = b.counts(queues)
    tim = b.timings(queues) if hasattr(b, "timings") else {}
    out(f"store: {b.describe()}")
    out(f"{'queue':12} {'kind':30} " + " ".join(f"{s:>9}" for s in B.STATES) + f" {'mean s':>8} {'max s':>8}")
    tot = {s: 0 for s in B.STATES}
    for (q, k), st in sorted(counts.items()):
        n, m, x = tim.get((q, k), (0, None, None))
        out(f"{q[:12]:12} {k[:30]:30} " + " ".join(f"{st.get(s, 0):>9}" for s in B.STATES)
            + f" {'' if m is None else f'{m:.1f}':>8} {'' if x is None else f'{x:.1f}':>8}")
        for s in B.STATES:
            tot[s] += st.get(s, 0)
    out(f"{'all':12} {'':30} " + " ".join(f"{tot[s]:>9}" for s in B.STATES))
    run = b.list(states=["running"], queues=queues, limit=None)
    if run:
        out("running:")
        table(run, out)
    ws = [w for w in b.workers() if w["state"] == "running"]
    if ws:
        out("workers:")
        for w in ws:
            stale = b.now() - (w["last_seen"] or 0) > 120
            out(f"  {w['id']:30} {w['slots']} slot(s)  since {_t(w['started_at'])}  last seen {_t(w['last_seen'])}"
                + ("  (not seen for 2 min: gone?)" if stale else ""))
    if any(b.stop_requested(w["started_at"] or 0) for w in ws):
        out("a stop is requested: the workers above take no new jobs (workers started later are not affected)")
    return tot


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m crop_engine.jobs", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", help="the SQLite queue file, or a postgresql:// URL (default: CROP_JOBS_DSN, CROP_JOBS_DB or "
                                 "this checkout's outputs/jobs/queue.db)")
    ap.add_argument("--dsn", help="a PostgreSQL connection string, URL or key=value (or CROP_JOBS_DSN)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    w = sub.add_parser("worker", help="run jobs")
    w.add_argument("--n", type=int, default=1, help="jobs at a time (child processes)")
    w.add_argument("--queue", nargs="+", help="only these queues")
    w.add_argument("--kinds", nargs="+", help="only these kinds")
    w.add_argument("--lease", type=float, default=120.0, help="lease (s), renewed every lease/4")
    w.add_argument("--poll", type=float, default=1.0)
    w.add_argument("--timeout", type=float, help="time limit (s) of a job without its own")
    w.add_argument("--exit-when-empty", action="store_true", help="exit when no job is queued or running")
    w.add_argument("--max-jobs", type=int, help="exit after starting this many attempts")
    w.add_argument("--run-dir", help="the attempts' specs, results and logs (default: CROP_JOBS_RUN_DIR, else <queue>_runs/ "
                                     "beside the SQLite file, or outputs/jobs/pg_<db>@<host>_<port>_runs/ for PostgreSQL)")

    def job_opts(p):
        p.add_argument("--queue", default="default")
        p.add_argument("--priority", type=int, default=0)
        p.add_argument("--max-attempts", type=int, default=3)
        p.add_argument("--backoff", type=float, default=30.0, help="seconds before the first retry (doubled each time)")
        p.add_argument("--timeout", type=float, help="wall-clock limit of one attempt (s)")

    s = sub.add_parser("submit", help="queue a job (or a file of them)")
    s.add_argument("kind", nargs="?")
    s.add_argument("--args", default="{}", help="the job's arguments, a JSON object")
    s.add_argument("--dedupe", help="dedupe key: not queued again while one is queued, running or done")
    s.add_argument("--file", help="JSON lines: one job per line")
    job_opts(s)

    st = sub.add_parser("status", help="counts per queue and kind, running jobs, workers")
    st.add_argument("--queue", nargs="+")

    ls = sub.add_parser("list", help="jobs, newest first")
    ls.add_argument("--state", nargs="+", choices=B.STATES)
    ls.add_argument("--kind", nargs="+")
    ls.add_argument("--queue", nargs="+")
    ls.add_argument("--limit", type=int, default=50)

    sh = sub.add_parser("show", help="one job in full")
    sh.add_argument("id", type=int)
    sh.add_argument("--log", action="store_true", help="also print its last attempt's log")

    r = sub.add_parser("retry", help="failed (or cancelled) jobs back to the queue")
    r.add_argument("ids", nargs="*", type=int)
    r.add_argument("--failed", action="store_true", help="every failed job")
    r.add_argument("--cancelled", action="store_true", help="also cancelled ones")
    r.add_argument("--queue", nargs="+")

    c = sub.add_parser("cancel", help="cancel queued (or running) jobs")
    c.add_argument("ids", nargs="*", type=int)
    c.add_argument("--queued", action="store_true", help="every queued job")
    c.add_argument("--running", action="store_true", help="also running ones (their workers stop them)")
    c.add_argument("--queue", nargs="+")
    c.add_argument("--kind", nargs="+")

    p = sub.add_parser("purge", help="delete finished jobs and their attempt folders")
    p.add_argument("--days", type=float, default=0.0, help="only those finished at least this long ago")
    p.add_argument("--states", nargs="+", default=list(B.TERMINAL), choices=list(B.TERMINAL))
    p.add_argument("--queue", nargs="+")

    sp = sub.add_parser("stop", help="ask every worker to finish its jobs and exit")
    sp.add_argument("--clear", action="store_true", help="withdraw the request (workers started later ignore it anyway)")

    rn = sub.add_parser("run", help="submit a batch, run a worker until it is done, print the outcome")
    rn.add_argument("--file", required=True, help="JSON lines: one job per line")
    rn.add_argument("--n", type=int, default=2)
    rn.add_argument("--lease", type=float, default=120.0)
    rn.add_argument("--no-worker", action="store_true", help="only wait (other workers run the jobs)")
    job_opts(rn)

    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    b = B.open_backend(a.db, a.dsn)

    if a.cmd == "worker":
        from crop_engine.jobs.worker import Worker
        Worker(b, n=a.n, queues=a.queue, kinds=a.kinds, lease_s=a.lease, poll_s=a.poll, exit_when_empty=a.exit_when_empty,
               max_jobs=a.max_jobs, run_dir=a.run_dir, default_timeout_s=a.timeout).run()
        return 0
    if a.cmd in ("submit", "run"):
        from crop_engine.jobs import job
        defaults = {"queue": a.queue, "priority": a.priority, "max_attempts": a.max_attempts, "backoff_s": a.backoff,
                    "timeout_s": a.timeout}
        if a.file:
            jobs = [job(j.pop("kind"), j.pop("args", {}), **j) for j in _read_jobs(a.file, defaults)]
        elif a.cmd == "submit" and a.kind:
            jobs = [job(a.kind, json.loads(a.args), dedupe_key=a.dedupe, **defaults)]
        else:
            ap.error("give a kind or --file")
        got = b.submit(jobs)
        n = {k: sum(1 for _, x in got if x == k) for k in ("new", "duplicate", "requeued")}
        print(f"submitted {len(got)}: {n['new']} new, {n['duplicate']} already queued or done, {n['requeued']} queued "
              f"again; ids {got[0][0]}..{got[-1][0]}" if got else "nothing submitted")
        if a.cmd == "submit":
            return 0
        ids = [i for i, _ in got]
        t0 = time.time()
        if not a.no_worker:
            from crop_engine.jobs.worker import Worker
            Worker(b, n=a.n, queues=[a.queue], lease_s=a.lease, exit_when_empty=True).run()
        from crop_engine.jobs import wait
        jobs = wait(ids, backend=b, log=lambda m: print(m, flush=True))
        bad = [j for j in jobs.values() if j["state"] != "done"]
        print(f"{len(ids) - len(bad)}/{len(ids)} done in {time.time() - t0:.0f} s")
        if bad:
            table(bad)
        return 1 if bad else 0
    if a.cmd == "status":
        status(b, a.queue)
        return 0
    if a.cmd == "list":
        table(b.list(a.state, a.kind, a.queue, a.limit))
        return 0
    if a.cmd == "show":
        j = b.get(a.id)
        if j is None:
            print(f"no job {a.id}")
            return 1
        for k, v in j.items():
            if k.endswith("_at") or k in ("not_before", "lease_until"):
                v = f"{v} ({_t(v)})" if v else v
            print(f"{k:13s} {json.dumps(v) if isinstance(v, (dict, list)) else v}")
        if a.log and j.get("log_path") and Path(j["log_path"]).exists():
            print(Path(j["log_path"]).read_text(encoding="utf-8", errors="replace"))
        return 0
    if a.cmd == "retry":
        if not a.ids and not a.failed and not a.cancelled:
            ap.error("give ids, --failed or --cancelled")
        states = (["failed"] if a.failed or a.ids else []) + (["cancelled"] if a.cancelled or a.ids else [])
        got = b.retry(a.ids or None, states, a.queue)
        print(f"queued again: {len(got)}")
        return 0
    if a.cmd == "cancel":
        if not a.ids and not a.queued and not a.running:
            ap.error("give ids, --queued or --running")
        states = (["queued"] if a.queued or a.ids else []) + (["running"] if a.running or a.ids else [])
        got = b.cancel(a.ids or None, states, a.queue, a.kind)
        print(f"cancelled: {len(got)}")
        return 0
    if a.cmd == "purge":
        rows = b.purge(a.states, a.days * 86400, a.queue)
        for _, log_path in rows:
            if log_path:
                shutil.rmtree(Path(log_path).parent, ignore_errors=True)
        print(f"purged: {len(rows)}")
        return 0
    if a.cmd == "stop":
        b.request_stop(not a.clear)
        print("stop withdrawn" if a.clear else "stop requested: workers finish their running jobs and exit")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())

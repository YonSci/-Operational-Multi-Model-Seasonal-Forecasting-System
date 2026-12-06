"""
A worker: up to n jobs at a time, each attempt in its own child process (crop_engine.jobs.child) under the job's
wall-clock limit, started by crop_engine/proc.py: on Windows in a kill-on-close job object, so a child stopped at its
limit leaves nothing running (its own pool workers included), and if the worker itself dies its children die with it
(the job handles close); elsewhere in its own process group.

The loop (every poll_s): finished children are recorded (done, or failed and queued again after the backoff while
attempts remain); a child past its deadline is stopped and its attempt failed; the leases of the running jobs are
renewed every heartbeat (lease_s / 4), and a job that is no longer this worker's (cancelled, or recovered by another
worker after a lease expired) is stopped; free slots claim new jobs. A worker that dies stops heartbeating: its jobs'
leases expire and the next claim (by any worker) queues them again.

Stopping: a stop request (`python -m crop_engine.jobs stop`, or a first Ctrl+C / SIGTERM) lets the running jobs finish
and claims nothing new; a second Ctrl+C (or stop(now=True)) stops the children and gives their jobs back to the queue
without counting the attempt.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

from crop_engine import proc
from crop_engine.jobs import registry
from crop_engine.jobs.backend import host as _host

CODE_ROOT = Path(__file__).resolve().parents[2]                     # the checkout whose crop_engine the children import


def _log(m):
    print(f"[{time.strftime('%H:%M:%S')}] jobs: {m}", flush=True)


class _Running:
    def __init__(self, job, p, handle, deadline, run_dir, logf):
        self.job, self.p, self.handle, self.deadline, self.run_dir, self.logf = job, p, handle, deadline, run_dir, logf
        self.last_beat = time.time()


class Worker:
    def __init__(self, backend, n=1, queues=None, kinds=None, lease_s=120.0, poll_s=1.0, exit_when_empty=False,
                 max_jobs=None, run_dir=None, default_timeout_s=None, python=None, env=None, keep_runs=True, log=_log):
        self.b = backend
        self.n, self.queues, self.kinds = int(n), queues, kinds
        self.lease_s, self.poll_s = float(lease_s), float(poll_s)
        self.exit_when_empty, self.max_jobs = exit_when_empty, max_jobs
        run_dir = run_dir or os.environ.get("CROP_JOBS_RUN_DIR")         # else SQLite: <queue>_runs/ beside the file;
        self.run_dir = Path(run_dir) if run_dir else Path(backend.default_run_dir())   # PostgreSQL: outputs/jobs/
        self.default_timeout_s = default_timeout_s
        self.python = python or sys.executable
        self.env = env
        self.keep_runs = keep_runs
        self.log = log
        self.host = _host()
        self.id = f"{self.host}-{os.getpid()}-{uuid.uuid4().hex[:4]}"
        self.running = {}
        self.started = 0
        self._stop, self._now = False, False

    # ── control ───────────────────────────────────────────────────────────
    @property
    def stopped(self):
        """True once the worker was asked to stop (a stop request, Ctrl+C, stop())."""
        return self._stop

    def stop(self, now=False):
        self._stop = True
        self._now = self._now or now

    def _signals(self):
        def handler(signum, frame):
            if self._stop:
                self.log("second interrupt: stopping the running jobs (they go back to the queue)")
                self.stop(now=True)
            else:
                self.log("interrupt: no new jobs; waiting for the running ones (interrupt again to stop them)")
                self.stop()
        for s in ("SIGINT", "SIGTERM", "SIGBREAK"):
            if hasattr(signal, s):
                try:
                    signal.signal(getattr(signal, s), handler)
                except ValueError:                                       # not the main thread
                    pass

    # ── one child ─────────────────────────────────────────────────────────
    def _launch(self, job):
        d = self.run_dir / f"{job['id']}"
        d.mkdir(parents=True, exist_ok=True)
        res = d / f"result-{job['attempts']}.json"
        if res.exists():
            res.unlink()
        spec = {"kind": job["kind"], "target": registry.target(job["kind"]), "args": job["args"], "job_id": job["id"],
                "attempt": job["attempts"], "result_path": str(res)}
        sp = d / f"spec-{job['attempts']}.json"
        sp.write_text(json.dumps(spec), encoding="utf-8")
        logp = d / f"attempt-{job['attempts']}.log"
        logf = open(logp, "ab")
        env = dict(self.env if self.env is not None else os.environ)
        for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):     # one BLAS thread per process
            env.setdefault(k, "1")
        env["PYTHONPATH"] = str(CODE_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["CROP_JOBS_JOB_ID"] = str(job["id"])
        p, handle = proc.start([self.python, "-m", "crop_engine.jobs.child", str(sp)], cwd=str(CODE_ROOT), env=env,
                               stdout=logf, stderr=subprocess.STDOUT)
        if hasattr(self.b, "set_log"):
            self.b.set_log(job["id"], logp)
        t = job.get("timeout_s") or self.default_timeout_s
        deadline = time.time() + float(t) if t else None
        self.running[job["id"]] = _Running(job, p, handle, deadline, d, logf)
        self.started += 1
        self.log(f"job {job['id']} {job['kind']} attempt {job['attempts']}/{job['max_attempts']}: started (pid {p.pid})")

    def _close(self, r):
        proc.release(r.handle)
        try:
            r.logf.close()
        except OSError:
            pass
        self.running.pop(r.job["id"], None)

    def _outcome(self, r, rc):
        res = r.run_dir / f"result-{r.job['attempts']}.json"
        out = None
        if res.exists():
            try:
                out = json.loads(res.read_text(encoding="utf-8"))
            except ValueError:
                out = None
        if rc == 0 and out and out.get("ok"):
            return True, out.get("result")
        if out and not out.get("ok"):
            return False, out.get("error") or f"exit code {rc}"
        return False, f"the child process ended with exit code {rc} and no result{_tail(r.run_dir, r.job['attempts'])}"

    def _reap(self):
        now = time.time()
        for jid, r in list(self.running.items()):
            rc = r.p.poll()
            if rc is not None:
                ok, val = self._outcome(r, rc)
                self._close(r)
                if ok and not self.b.finish(jid, self.id, val):
                    self.log(f"job {jid} {r.job['kind']}: ended, but it is no longer this worker's (cancelled, or "
                             f"its lease expired): the result is not recorded")
                elif ok:
                    self.log(f"job {jid} {r.job['kind']}: done in {now - r.job['started_at']:.1f} s")
                else:
                    state = self.b.fail(jid, self.id, val)
                    self.log(f"job {jid} {r.job['kind']}: attempt {r.job['attempts']} failed ({state}): "
                             f"{val.strip().splitlines()[-1][:200] if val else ''}")
                if not self.keep_runs and ok:
                    shutil.rmtree(r.run_dir, ignore_errors=True)
                continue
            if r.deadline is not None and now >= r.deadline:
                proc.stop(r.p, r.handle)
                self._close(r)
                lim = r.job.get("timeout_s") or self.default_timeout_s
                state = self.b.fail(jid, self.id, f"time limit of {float(lim):g} s reached: stopped")
                self.log(f"job {jid} {r.job['kind']}: stopped at its time limit ({state})")
                continue
            if now - r.last_beat >= self.lease_s / 4:
                r.last_beat = now
                if not self.b.heartbeat(jid, self.id, self.lease_s):
                    proc.stop(r.p, r.handle)
                    self._close(r)
                    self.log(f"job {jid}: no longer this worker's (cancelled, or its lease expired): stopped")

    def _fill(self):
        while len(self.running) < self.n and not self._stop:
            if self.max_jobs is not None and self.started >= self.max_jobs:
                return
            job = self.b.claim(self.id, self.host, self.lease_s, self.queues, self.kinds)
            if job is None:
                return
            try:
                self._launch(job)
            except Exception as exc:                                     # e.g. an unknown kind: the job fails, not the worker
                self.b.fail(job["id"], self.id, f"could not start: {type(exc).__name__}: {exc}", retry=False)
                self.log(f"job {job['id']}: could not start: {exc}")

    def _pending(self):
        """Jobs this worker could still run: queued (now or after a backoff) or running anywhere."""
        n = 0
        for (q, k), st in self.b.counts(self.queues).items():
            if self.kinds and k not in self.kinds:
                continue
            n += st.get("queued", 0) + st.get("running", 0)
        return n

    def run(self, install_signals=True):
        """Run until stopped (or, with exit_when_empty, until no job is queued or running). Returns the number of
        attempts started."""
        if install_signals:
            self._signals()
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.b.worker_seen(self.id, self.host, os.getpid(), self.n, ",".join(self.queues or []), "running")
        self.t_start = self.b.now()                                      # the store's clock, as a stop request's
        self.log(f"worker {self.id}: {self.n} slot(s), lease {self.lease_s:g} s")
        last_seen = time.time()
        try:
            while True:
                if not self._stop and self.b.stop_requested(self.t_start):
                    self.log("stop requested: no new jobs")
                    self.stop()
                if self._now:
                    break
                self._reap()
                self._fill()
                if self._stop and not self.running:
                    break
                if self.max_jobs is not None and self.started >= self.max_jobs and not self.running:
                    break
                if self.exit_when_empty and not self.running and not self._pending():
                    break
                if time.time() - last_seen > 30:
                    self.b.worker_seen(self.id, self.host, os.getpid(), self.n, ",".join(self.queues or []), "running")
                    last_seen = time.time()
                time.sleep(self.poll_s)
        finally:
            for jid, r in list(self.running.items()):                    # stopped now: back to the queue
                proc.stop(r.p, r.handle)
                self._close(r)
                self.b.release(jid, self.id)
                self.log(f"job {jid}: stopped with the worker, back in the queue")
            self.b.worker_seen(self.id, self.host, os.getpid(), self.n, ",".join(self.queues or []), "stopped")
        self.log(f"worker {self.id}: stopped after {self.started} attempt(s)")
        return self.started


def _tail(run_dir, attempt, n=600):
    p = Path(run_dir) / f"attempt-{attempt}.log"
    try:
        t = p.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    return f"; log: ...{t[-n:]}" if t else ""

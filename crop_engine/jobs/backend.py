"""
The queue's storage: a small interface (Backend) and its SQLite implementation (one file, WAL; the default); the
PostgreSQL one, for workers on several machines sharing one queue, is in pg.py (open_backend picks it for a
postgresql:// URL).

A job row:
  id, queue, kind, args (JSON), priority (higher first), dedupe_key (unique: the same work is not queued twice),
  state (queued, running, done, failed, cancelled), attempts / max_attempts, backoff_s (the wait before a retry,
  doubled at each attempt, at most BACKOFF_MAX_S), timeout_s (wall-clock limit of one attempt), not_before (a retry's
  earliest start), lease_until (a running job's lease, renewed by its worker's heartbeat), worker / host, created_at,
  started_at, finished_at, heartbeat_at, result (JSON: what the job function returned, e.g. the path of its output),
  error (the last attempt's error), log_path (the last attempt's stdout and stderr, on the worker's host).

Times are time.time() seconds (UTC epoch; PostgreSQL: the server's clock). A running job whose lease has passed belongs to a worker that died (or a
machine that slept): the next claim puts it back in the queue (or fails it when its attempts are used up).
"""
import json
import os
import socket
import sqlite3
import threading
import time
from pathlib import Path

STATES = ("queued", "running", "done", "failed", "cancelled")
ACTIVE = ("queued", "running")
TERMINAL = ("done", "failed", "cancelled")
BACKOFF_MAX_S = 3600.0

COLUMNS = ("id", "queue", "kind", "args", "priority", "dedupe_key", "state", "attempts", "max_attempts", "backoff_s",
           "timeout_s", "not_before", "lease_until", "worker", "host", "created_at", "started_at", "finished_at",
           "heartbeat_at", "result", "error", "log_path")

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    queue TEXT NOT NULL DEFAULT 'default',
    kind TEXT NOT NULL,
    args TEXT NOT NULL DEFAULT '{}',
    priority INTEGER NOT NULL DEFAULT 0,
    dedupe_key TEXT UNIQUE,
    state TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    backoff_s REAL NOT NULL DEFAULT 30,
    timeout_s REAL,
    not_before REAL NOT NULL DEFAULT 0,
    lease_until REAL,
    worker TEXT,
    host TEXT,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    heartbeat_at REAL,
    result TEXT,
    error TEXT,
    log_path TEXT
);
CREATE INDEX IF NOT EXISTS jobs_claim ON jobs (state, queue, priority DESC, id);
CREATE TABLE IF NOT EXISTS workers (
    id TEXT PRIMARY KEY,
    host TEXT, pid INTEGER, slots INTEGER, queue TEXT,
    started_at REAL, last_seen REAL, state TEXT
);
CREATE TABLE IF NOT EXISTS control (key TEXT PRIMARY KEY, value TEXT);
"""


def backoff(base_s, attempts):
    """The wait before the next attempt after `attempts` failed ones: base, 2 x base, 4 x base ... at most
    BACKOFF_MAX_S."""
    return min(BACKOFF_MAX_S, float(base_s) * 2 ** max(0, attempts - 1))


class Backend:
    """What a worker and the CLI need from the store. Every method is atomic on its own."""

    def submit(self, jobs):
        """jobs: dicts with kind and optionally args, queue, priority, dedupe_key, max_attempts, backoff_s, timeout_s,
        not_before. Returns [(id, "new" | "duplicate" | "requeued")]: a dedupe key already queued, running or done is
        a duplicate (nothing queued); one that failed or was cancelled is queued again with its attempts reset."""
        raise NotImplementedError

    def claim(self, worker, host, lease_s, queues=None, kinds=None):
        """The next job to run (queued, its not_before passed; highest priority, then oldest), now running under this
        worker with a lease of lease_s; None if there is none. Expired leases are recovered first."""
        raise NotImplementedError

    def heartbeat(self, job_id, worker, lease_s):
        """Renew the lease. False if the job is no longer this worker's running job (cancelled, or recovered after
        its lease expired): the worker stops it."""
        raise NotImplementedError

    def finish(self, job_id, worker, result=None):
        raise NotImplementedError

    def fail(self, job_id, worker, error, retry=True):
        """The attempt failed: queued again after the backoff while attempts remain (and retry), else failed.
        Returns the new state."""
        raise NotImplementedError

    def release(self, job_id, worker):
        """Give a running job back to the queue without counting the attempt (the worker is stopping)."""
        raise NotImplementedError

    def recover_expired(self):
        """Running jobs whose lease has passed → queued (or failed when their attempts are used up). Returns their ids."""
        raise NotImplementedError

    def get(self, job_id):
        raise NotImplementedError

    def list(self, states=None, kinds=None, queues=None, limit=50, ids=None):
        raise NotImplementedError

    def counts(self, queues=None):
        """{(queue, kind): {state: n}}."""
        raise NotImplementedError

    def retry(self, ids=None, states=("failed",), queues=None):
        """Failed (or cancelled) jobs → queued, attempts reset. Returns the ids."""
        raise NotImplementedError

    def cancel(self, ids=None, states=("queued",), queues=None, kinds=None):
        """Queued (or running) jobs → cancelled; a running one's worker stops it at its next heartbeat."""
        raise NotImplementedError

    def purge(self, states=TERMINAL, older_than_s=0.0, queues=None):
        """Delete finished jobs older than older_than_s. Returns [(id, log_path)]."""
        raise NotImplementedError

    # workers
    def worker_seen(self, worker, host, pid, slots, queue, state):
        raise NotImplementedError

    def workers(self):
        raise NotImplementedError

    def request_stop(self, value=True):
        """Ask the workers running now to finish their jobs and exit (value False: withdraw the request)."""
        raise NotImplementedError

    def stop_requested(self, since=0.0):
        """Whether a stop was requested after `since` (a worker's start, from now(): workers started later are not
        stopped)."""
        raise NotImplementedError

    # helpers with defaults
    def now(self):
        """The store's clock (PostgreSQL: the server's, shared by every machine)."""
        return time.time()

    def describe(self):
        """The store, for messages (never with a password)."""
        return type(self).__name__

    def default_run_dir(self):
        """Where a worker keeps its attempts' specs, results and logs when given none."""
        return Path.cwd() / "jobs_runs"


def _row(r):
    d = dict(zip(COLUMNS, r))
    d["args"] = json.loads(d["args"] or "{}")
    d["result"] = json.loads(d["result"]) if d["result"] is not None else None
    return d


class SQLiteBackend(Backend):
    """One SQLite file in WAL mode: every worker process and the CLI open it; a claim is one IMMEDIATE transaction
    (the write lock), so two workers never take the same job. For workers on one machine (or a local disk shared by
    processes): SQLite over a network share is not safe; use a PostgreSQL backend across machines."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self.con.executescript(SCHEMA)

    @property
    def con(self):
        loc = self._local                                                # a connection per thread, never across processes
        if getattr(loc, "con", None) is None or loc.pid != os.getpid():
            loc.con = sqlite3.connect(str(self.path), timeout=60, isolation_level=None)
            loc.con.execute("PRAGMA journal_mode=WAL")
            loc.con.execute("PRAGMA synchronous=NORMAL")
            loc.con.execute("PRAGMA busy_timeout=60000")
            loc.pid = os.getpid()
        return loc.con

    def close(self):
        if getattr(self._local, "con", None) is not None:
            self._local.con.close()
            self._local.con = None

    def __repr__(self):
        return f"SQLiteBackend({str(self.path)!r})"

    def describe(self):
        return str(self.path)

    def default_run_dir(self):
        """<queue>_runs/ beside the queue file: two queues never share job folders."""
        return self.path.parent / f"{self.path.stem}_runs"

    class _Tx:
        def __init__(self, con):
            self.con = con

        def __enter__(self):
            for i in range(50):                                          # BEGIN IMMEDIATE waits busy_timeout; retry on top
                try:
                    self.con.execute("BEGIN IMMEDIATE")
                    break
                except sqlite3.OperationalError as exc:
                    if "locked" not in str(exc) or i == 49:
                        raise
                    time.sleep(0.05 * (i + 1))
            return self.con

        def __exit__(self, et, ev, tb):
            self.con.execute("ROLLBACK" if et else "COMMIT")
            return False

    def _tx(self):
        return self._Tx(self.con)

    @staticmethod
    def _where(states=None, kinds=None, queues=None, ids=None, extra=None):
        """A WHERE clause and its parameters; extra: [(sql, [params])] added with AND."""
        cl, p = [], []
        for col, vals in (("state", states), ("kind", kinds), ("queue", queues), ("id", ids)):
            if vals:
                vals = list(vals)
                cl.append(f"{col} IN ({','.join('?' * len(vals))})")
                p += vals
        for sql, ps in extra or []:
            cl.append(sql)
            p += list(ps)
        return (" WHERE " + " AND ".join(cl)) if cl else "", p

    # ── jobs ──────────────────────────────────────────────────────────────
    def submit(self, jobs):
        now = time.time()
        out = []
        with self._tx() as c:
            for j in jobs:
                key = j.get("dedupe_key")
                if key is not None:
                    r = c.execute("SELECT id, state FROM jobs WHERE dedupe_key = ?", (key,)).fetchone()
                    if r is not None:
                        if r[1] in ("queued", "running", "done"):
                            out.append((r[0], "duplicate"))
                            continue
                        c.execute("UPDATE jobs SET state='queued', attempts=0, not_before=?, error=NULL, worker=NULL, "
                                  "lease_until=NULL, args=?, priority=? WHERE id=?",
                                  (float(j.get("not_before", 0)), json.dumps(j.get("args", {})), int(j.get("priority", 0)),
                                   r[0]))
                        out.append((r[0], "requeued"))
                        continue
                cur = c.execute(
                    "INSERT INTO jobs (queue, kind, args, priority, dedupe_key, max_attempts, backoff_s, timeout_s, "
                    "not_before, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (j.get("queue", "default"), j["kind"], json.dumps(j.get("args", {})), int(j.get("priority", 0)), key,
                     int(j.get("max_attempts", 3)), float(j.get("backoff_s", 30)), j.get("timeout_s"),
                     float(j.get("not_before", 0)), now))
                out.append((cur.lastrowid, "new"))
        return out

    def _recover(self, c, now):
        rows = c.execute("SELECT id, attempts, max_attempts, backoff_s, worker, host FROM jobs "
                         "WHERE state='running' AND lease_until < ?", (now,)).fetchall()
        for jid, att, mx, bo, w, h in rows:
            err = f"lease expired: worker {w} on {h} stopped heartbeating (died, killed or asleep)"
            if att >= mx:
                c.execute("UPDATE jobs SET state='failed', finished_at=?, error=?, lease_until=NULL WHERE id=?",
                          (now, err, jid))
            else:
                c.execute("UPDATE jobs SET state='queued', not_before=?, error=?, lease_until=NULL, worker=NULL "
                          "WHERE id=?", (now + backoff(bo, att), err, jid))
        return [r[0] for r in rows]

    def recover_expired(self):
        with self._tx() as c:
            return self._recover(c, time.time())

    def claim(self, worker, host, lease_s, queues=None, kinds=None):
        now = time.time()
        with self._tx() as c:
            self._recover(c, now)
            where, p = self._where(["queued"], kinds, queues, extra=[("not_before <= ?", [now])])
            r = c.execute(f"SELECT id FROM jobs{where} ORDER BY priority DESC, id LIMIT 1", p).fetchone()
            if r is None:
                return None
            c.execute("UPDATE jobs SET state='running', attempts=attempts+1, worker=?, host=?, started_at=?, "
                      "heartbeat_at=?, lease_until=?, finished_at=NULL WHERE id=?",
                      (worker, host, now, now, now + lease_s, r[0]))
            return _row(c.execute(f"SELECT {','.join(COLUMNS)} FROM jobs WHERE id=?", (r[0],)).fetchone())

    def heartbeat(self, job_id, worker, lease_s):
        now = time.time()
        with self._tx() as c:
            n = c.execute("UPDATE jobs SET heartbeat_at=?, lease_until=? WHERE id=? AND worker=? AND state='running'",
                          (now, now + lease_s, job_id, worker)).rowcount
        return n == 1

    def set_log(self, job_id, path):
        with self._tx() as c:
            c.execute("UPDATE jobs SET log_path=? WHERE id=?", (str(path), job_id))

    def finish(self, job_id, worker, result=None):
        with self._tx() as c:
            n = c.execute("UPDATE jobs SET state='done', finished_at=?, result=?, error=NULL, lease_until=NULL "
                          "WHERE id=? AND worker=? AND state='running'",
                          (time.time(), json.dumps(result), job_id, worker)).rowcount
        return n == 1

    def fail(self, job_id, worker, error, retry=True):
        now = time.time()
        with self._tx() as c:
            r = c.execute("SELECT attempts, max_attempts, backoff_s FROM jobs WHERE id=? AND worker=? AND state='running'",
                          (job_id, worker)).fetchone()
            if r is None:
                return None
            att, mx, bo = r
            if retry and att < mx:
                c.execute("UPDATE jobs SET state='queued', not_before=?, error=?, lease_until=NULL, worker=NULL, "
                          "finished_at=? WHERE id=?", (now + backoff(bo, att), error, now, job_id))
                return "queued"
            c.execute("UPDATE jobs SET state='failed', finished_at=?, error=?, lease_until=NULL WHERE id=?",
                      (now, error, job_id))
            return "failed"

    def release(self, job_id, worker):
        with self._tx() as c:
            n = c.execute("UPDATE jobs SET state='queued', attempts=MAX(attempts-1, 0), lease_until=NULL, worker=NULL, "
                          "not_before=0 WHERE id=? AND worker=? AND state='running'", (job_id, worker)).rowcount
        return n == 1

    def get(self, job_id):
        r = self.con.execute(f"SELECT {','.join(COLUMNS)} FROM jobs WHERE id=?", (job_id,)).fetchone()
        return _row(r) if r else None

    def list(self, states=None, kinds=None, queues=None, limit=50, ids=None):
        where, p = self._where(states, kinds, queues, ids)
        q = f"SELECT {','.join(COLUMNS)} FROM jobs{where} ORDER BY id DESC" + (" LIMIT ?" if limit else "")
        return [_row(r) for r in self.con.execute(q, p + ([limit] if limit else [])).fetchall()]

    def counts(self, queues=None):
        where, p = self._where(queues=queues)
        out = {}
        for q, k, s, n in self.con.execute(f"SELECT queue, kind, state, COUNT(*) FROM jobs{where} "
                                           "GROUP BY queue, kind, state", p).fetchall():
            out.setdefault((q, k), {})[s] = n
        return out

    def timings(self, queues=None):
        """{(queue, kind): (n done, mean s, max s)} of the jobs done."""
        where, p = self._where(["done"], queues=queues)
        return {(q, k): (n, m, x) for q, k, n, m, x in self.con.execute(
            f"SELECT queue, kind, COUNT(*), AVG(finished_at-started_at), MAX(finished_at-started_at) FROM jobs{where} "
            "GROUP BY queue, kind", p).fetchall()}

    def retry(self, ids=None, states=("failed",), queues=None):
        with self._tx() as c:
            where, p = self._where(states, None, queues, ids)
            got = [r[0] for r in c.execute(f"SELECT id FROM jobs{where}", p).fetchall()]
            if got:
                c.execute(f"UPDATE jobs SET state='queued', attempts=0, not_before=0, worker=NULL, lease_until=NULL "
                          f"WHERE id IN ({','.join('?' * len(got))})", got)
        return got

    def cancel(self, ids=None, states=("queued",), queues=None, kinds=None):
        with self._tx() as c:
            where, p = self._where(states, kinds, queues, ids)
            got = [r[0] for r in c.execute(f"SELECT id FROM jobs{where}", p).fetchall()]
            if got:
                c.execute(f"UPDATE jobs SET state='cancelled', finished_at=?, lease_until=NULL "
                          f"WHERE id IN ({','.join('?' * len(got))}) AND state IN ('queued', 'running')",
                          [time.time()] + got)
        return got

    def purge(self, states=TERMINAL, older_than_s=0.0, queues=None):
        with self._tx() as c:
            where, p = self._where(states, None, queues,
                                   extra=[("COALESCE(finished_at, created_at) <= ?", [time.time() - older_than_s])])
            rows = c.execute(f"SELECT id, log_path FROM jobs{where}", p).fetchall()
            if rows:
                c.execute(f"DELETE FROM jobs WHERE id IN ({','.join('?' * len(rows))})", [r[0] for r in rows])
        return rows

    # ── workers ───────────────────────────────────────────────────────────
    def worker_seen(self, worker, host, pid, slots, queue, state):
        now = time.time()
        with self._tx() as c:
            c.execute("INSERT INTO workers (id, host, pid, slots, queue, started_at, last_seen, state) "
                      "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen, "
                      "state=excluded.state", (worker, host, pid, slots, queue, now, now, state))

    def workers(self):
        cols = ("id", "host", "pid", "slots", "queue", "started_at", "last_seen", "state")
        return [dict(zip(cols, r)) for r in self.con.execute(
            f"SELECT {','.join(cols)} FROM workers ORDER BY started_at DESC").fetchall()]

    def request_stop(self, value=True):
        with self._tx() as c:
            c.execute("INSERT INTO control (key, value) VALUES ('stop', ?) ON CONFLICT(key) DO UPDATE SET "
                      "value=excluded.value", (repr(time.time()) if value else "0",))

    def stop_requested(self, since=0.0):
        r = self.con.execute("SELECT value FROM control WHERE key='stop'").fetchone()
        return bool(r) and float(r[0]) > since


def default_db():
    """CROP_JOBS_DB, else outputs/jobs/queue.db of the checkout whose code runs (not CROP_ENGINE_BASE's: a worktree
    run against the main checkout's data keeps its queue in the worktree). CROP_JOBS_DB may be a postgresql:// URL."""
    if os.environ.get("CROP_JOBS_DB"):
        v = os.environ["CROP_JOBS_DB"]
        return v if _is_url(v) else Path(v)
    return Path(__file__).resolve().parents[2] / "outputs" / "jobs" / "queue.db"


def _is_url(x):
    return x is not None and str(x).lower().startswith(("postgresql:", "postgres:"))


def open_backend(db=None, dsn=None):
    """The queue's store:
      dsn (any libpq connection string)                  -> PostgreSQL
      db: a postgresql:// (or postgres://) URL           -> PostgreSQL (also when a caller wrapped it in a Path)
      db: a path                                         -> SQLite
      neither: CROP_JOBS_DSN (PostgreSQL), else default_db() (CROP_JOBS_DB, a URL or a path; else this checkout's
      outputs/jobs/queue.db)."""
    if dsn is None and db is not None and _is_url(db):
        dsn = db
    if dsn is None and db is None:
        dsn = os.environ.get("CROP_JOBS_DSN") or None
        if dsn is None:
            db = default_db()
            dsn = db if _is_url(db) else None
    if dsn:
        from crop_engine.jobs.pg import PostgresBackend
        return PostgresBackend(dsn)
    return SQLiteBackend(db)


def __getattr__(name):                                                   # backend.PostgresBackend, imported when asked
    if name == "PostgresBackend":
        from crop_engine.jobs.pg import PostgresBackend
        return PostgresBackend
    raise AttributeError(name)


def host():
    return socket.gethostname()

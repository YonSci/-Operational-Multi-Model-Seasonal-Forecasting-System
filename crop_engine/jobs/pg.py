"""
The queue in a shared PostgreSQL database (workers on several machines; crop_engine/jobs/backend.py has the
interface, the SQLite store and the row's fields). Selected by a URL: `--db postgresql://user@host:5432/dbname`, or
CROP_JOBS_DSN (any libpq connection string), or CROP_JOBS_DB set to such a URL.

The same rows and rules as the SQLite store, with:
  - the tables crop_jobs, crop_job_workers and crop_job_control (prefixed: the database may hold other things),
    created on first use (under an advisory lock, so workers starting together do not race);
  - the server's clock for every time stored (extract(epoch from now()), seconds): leases, backoffs and the stop
    request do not depend on the machines' clocks agreeing;
  - a claim is one transaction: expired leases are recovered (FOR UPDATE SKIP LOCKED), then one statement takes the
    next job with SELECT ... FOR UPDATE SKIP LOCKED: two workers never take the same job and never wait on each other;
  - submit: INSERT ... ON CONFLICT (dedupe_key) DO NOTHING, then the duplicate / requeue rules on the row it met;
  - psycopg 3 (pip install "psycopg[binary]"), a connection per process and thread, autocommit outside the
    transactions; a dropped connection is reopened and the call tried again (5 times, over about 30 s).

The password: keep it out of the URL (PGPASSWORD, or a pgpass file: %APPDATA%/postgresql/pgpass.conf on Windows,
~/.pgpass elsewhere); a URL on a command line is visible to other users of the machine. Nothing here prints it:
redact() masks it wherever the store is described.
"""
import json
import os
import re
import threading
import time
from pathlib import Path

from crop_engine.jobs.backend import BACKOFF_MAX_S, COLUMNS, TERMINAL, Backend, _row

T_JOBS, T_WORKERS, T_CONTROL = "crop_jobs", "crop_job_workers", "crop_job_control"
NOW = "extract(epoch from now())::float8"                               # the transaction's start, server clock
SCHEMA_LOCK = 72_416_001                                                # pg_advisory_xact_lock key of the schema

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {T_JOBS} (
    id BIGSERIAL PRIMARY KEY,
    queue TEXT NOT NULL DEFAULT 'default',
    kind TEXT NOT NULL,
    args TEXT NOT NULL DEFAULT '{{}}',
    priority INTEGER NOT NULL DEFAULT 0,
    dedupe_key TEXT UNIQUE,
    state TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    backoff_s DOUBLE PRECISION NOT NULL DEFAULT 30,
    timeout_s DOUBLE PRECISION,
    not_before DOUBLE PRECISION NOT NULL DEFAULT 0,
    lease_until DOUBLE PRECISION,
    worker TEXT,
    host TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    started_at DOUBLE PRECISION,
    finished_at DOUBLE PRECISION,
    heartbeat_at DOUBLE PRECISION,
    result TEXT,
    error TEXT,
    log_path TEXT
);
CREATE INDEX IF NOT EXISTS {T_JOBS}_claim ON {T_JOBS} (state, queue, priority DESC, id);
CREATE TABLE IF NOT EXISTS {T_WORKERS} (
    id TEXT PRIMARY KEY,
    host TEXT, pid INTEGER, slots INTEGER, queue TEXT,
    started_at DOUBLE PRECISION, last_seen DOUBLE PRECISION, state TEXT
);
CREATE TABLE IF NOT EXISTS {T_CONTROL} (key TEXT PRIMARY KEY, value TEXT);
"""

# the backoff of backend.backoff(), in SQL: base, 2 x base, 4 x base ... at most BACKOFF_MAX_S
BACKOFF = f"LEAST({BACKOFF_MAX_S}, backoff_s * power(2, GREATEST(0, attempts - 1)))"

_URL = re.compile(r"^(postgres(?:ql)?):[\\/]+(.*)$", re.I)


def is_url(x):
    """Whether a --db value names a PostgreSQL database: postgresql://... or postgres://... (also as pathlib leaves
    it, postgresql:\\user@host\\db, when a caller wrapped the URL in a Path)."""
    return x is not None and bool(_URL.match(str(x)))


def as_url(x):
    """The URL of a --db value (undoing a Path's single slashes and backslashes)."""
    m = _URL.match(str(x))
    return f"{m.group(1)}://{m.group(2).replace(chr(92), '/')}"


def redact(dsn):
    """The connection string with its password masked: user:***@host, password=***."""
    s = str(dsn)
    s = re.sub(r"(://[^:/@\\]*:)[^@]*@", r"\1***@", s)
    return re.sub(r"(password\s*=\s*)('(?:[^'\\]|\\.)*'|[^\s&]+)", r"\1***", s, flags=re.I)


def _psycopg():
    try:
        import psycopg
    except ImportError as exc:
        raise ImportError("the PostgreSQL job queue needs psycopg 3: pip install \"psycopg[binary]\" "
                          "(optional in crop_engine/requirements.txt)") from exc
    return psycopg


class PostgresBackend(Backend):
    """The queue in a PostgreSQL database shared by workers on several machines."""

    RETRIES = 5

    def __init__(self, dsn):
        self._pg = _psycopg()
        self.dsn = as_url(dsn) if is_url(dsn) else str(dsn)
        self._local = threading.local()
        self._call(self._create)

    def __repr__(self):
        return f"PostgresBackend({self.describe()!r})"

    def describe(self):
        return redact(self.dsn)

    # ── connections ───────────────────────────────────────────────────────
    def _connect(self):
        conninfo = self._pg.conninfo
        kw = conninfo.conninfo_to_dict(self.dsn)
        for k, v in (("application_name", "crop_engine.jobs"), ("connect_timeout", "15"), ("keepalives", "1"),
                     ("keepalives_idle", "60"), ("keepalives_interval", "10"), ("keepalives_count", "3")):
            kw.setdefault(k, v)
        return self._pg.connect(conninfo.make_conninfo(**kw), autocommit=True)

    @property
    def con(self):
        loc = self._local                                                # a connection per thread, never across processes
        if getattr(loc, "con", None) is None or loc.pid != os.getpid() or loc.con.closed or loc.con.broken:
            loc.con = self._connect()
            loc.pid = os.getpid()
        return loc.con

    def close(self):
        con = getattr(self._local, "con", None)
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
            self._local.con = None

    def _call(self, fn, *a):
        """fn(connection, *a) in a transaction; a lost connection is reopened and fn tried again."""
        for i in range(self.RETRIES + 1):
            try:
                con = self.con
                with con.transaction():
                    return fn(con, *a)
            except self._pg.OperationalError:
                self.close()
                if i == self.RETRIES:
                    raise
                time.sleep(min(16.0, 2.0 ** i))

    @staticmethod
    def _create(c):
        c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
        for stmt in SCHEMA.split(";"):
            if stmt.strip():
                c.execute(stmt)

    @staticmethod
    def _where(states=None, kinds=None, queues=None, ids=None, extra=None):
        cl, p = [], []
        for col, vals in (("state", states), ("kind", kinds), ("queue", queues), ("id", ids)):
            if vals:
                cl.append(f"{col} = ANY(%s)")
                p.append([int(v) for v in vals] if col == "id" else [str(v) for v in vals])
        for sql, ps in extra or []:
            cl.append(sql)
            p += list(ps)
        return (" WHERE " + " AND ".join(cl)) if cl else "", p

    def now(self):
        return self._call(lambda c: c.execute("SELECT extract(epoch from clock_timestamp())::float8").fetchone()[0])

    def default_run_dir(self):
        """outputs/jobs/pg_<dbname>@<host>_<port>_runs of this checkout (an attempt's log stays on its worker's
        machine; job ids are per database)."""
        i = self.con.info
        name = re.sub(r"[^A-Za-z0-9_.@-]+", "_", f"pg_{i.dbname}@{i.host}_{i.port}")
        return Path(__file__).resolve().parents[2] / "outputs" / "jobs" / f"{name}_runs"

    # ── jobs ──────────────────────────────────────────────────────────────
    def submit(self, jobs):
        def tx(c):
            out = []
            for j in jobs:
                key = j.get("dedupe_key")
                vals = (j.get("queue", "default"), j["kind"], json.dumps(j.get("args", {})), int(j.get("priority", 0)),
                        key, int(j.get("max_attempts", 3)), float(j.get("backoff_s", 30)), j.get("timeout_s"),
                        float(j.get("not_before", 0)))
                r = c.execute(
                    f"INSERT INTO {T_JOBS} (queue, kind, args, priority, dedupe_key, max_attempts, backoff_s, "
                    f"timeout_s, not_before, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,{NOW}) "
                    "ON CONFLICT (dedupe_key) DO NOTHING RETURNING id", vals).fetchone()
                if r is not None:
                    out.append((r[0], "new"))
                    continue
                r = c.execute(f"SELECT id, state FROM {T_JOBS} WHERE dedupe_key = %s FOR UPDATE", (key,)).fetchone()
                if r[1] in ("queued", "running", "done"):
                    out.append((r[0], "duplicate"))
                    continue
                c.execute(f"UPDATE {T_JOBS} SET state='queued', attempts=0, not_before=%s, error=NULL, worker=NULL, "
                          "lease_until=NULL, args=%s, priority=%s WHERE id=%s",
                          (float(j.get("not_before", 0)), json.dumps(j.get("args", {})), int(j.get("priority", 0)),
                           r[0]))
                out.append((r[0], "requeued"))
            return out
        return self._call(tx)

    @staticmethod
    def _recover(c):
        return [r[0] for r in c.execute(
            f"UPDATE {T_JOBS} SET "
            "state = CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'queued' END, "
            f"finished_at = CASE WHEN attempts >= max_attempts THEN {NOW} ELSE finished_at END, "
            f"not_before = CASE WHEN attempts >= max_attempts THEN not_before ELSE {NOW} + {BACKOFF} END, "
            "worker = CASE WHEN attempts >= max_attempts THEN worker ELSE NULL END, "
            "error = 'lease expired: worker ' || COALESCE(worker, '?') || ' on ' || COALESCE(host, '?') "
            "|| ' stopped heartbeating (died, killed or asleep)', lease_until = NULL "
            f"WHERE id IN (SELECT id FROM {T_JOBS} WHERE state='running' AND lease_until < {NOW} "
            "FOR UPDATE SKIP LOCKED) RETURNING id").fetchall()]

    def recover_expired(self):
        return self._call(self._recover)

    def claim(self, worker, host, lease_s, queues=None, kinds=None):
        def tx(c):
            self._recover(c)
            where, p = self._where(["queued"], kinds, queues, extra=[(f"not_before <= {NOW}", [])])
            r = c.execute(
                f"UPDATE {T_JOBS} SET state='running', attempts=attempts+1, worker=%s, host=%s, started_at={NOW}, "
                f"heartbeat_at={NOW}, lease_until={NOW} + %s, finished_at=NULL "
                f"WHERE id = (SELECT id FROM {T_JOBS}{where} ORDER BY priority DESC, id LIMIT 1 FOR UPDATE SKIP LOCKED) "
                f"RETURNING {','.join(COLUMNS)}", [worker, host, float(lease_s)] + p).fetchone()
            return _row(r) if r else None
        return self._call(tx)

    def heartbeat(self, job_id, worker, lease_s):
        return self._call(lambda c: c.execute(
            f"UPDATE {T_JOBS} SET heartbeat_at={NOW}, lease_until={NOW} + %s WHERE id=%s AND worker=%s "
            "AND state='running'", (float(lease_s), job_id, worker)).rowcount == 1)

    def set_log(self, job_id, path):
        self._call(lambda c: c.execute(f"UPDATE {T_JOBS} SET log_path=%s WHERE id=%s", (str(path), job_id)))

    def finish(self, job_id, worker, result=None):
        return self._call(lambda c: c.execute(
            f"UPDATE {T_JOBS} SET state='done', finished_at={NOW}, result=%s, error=NULL, lease_until=NULL "
            "WHERE id=%s AND worker=%s AND state='running'", (json.dumps(result), job_id, worker)).rowcount == 1)

    def fail(self, job_id, worker, error, retry=True):
        again = "(%(retry)s AND attempts < max_attempts)"
        r = self._call(lambda c: c.execute(
            f"UPDATE {T_JOBS} SET state = CASE WHEN {again} THEN 'queued' ELSE 'failed' END, "
            f"not_before = CASE WHEN {again} THEN {NOW} + {BACKOFF} ELSE not_before END, "
            f"worker = CASE WHEN {again} THEN NULL ELSE worker END, "
            f"error=%(error)s, finished_at={NOW}, lease_until=NULL "
            "WHERE id=%(id)s AND worker=%(worker)s AND state='running' RETURNING state",
            {"retry": bool(retry), "error": error, "id": job_id, "worker": worker}).fetchone())
        return r[0] if r else None

    def release(self, job_id, worker):
        return self._call(lambda c: c.execute(
            f"UPDATE {T_JOBS} SET state='queued', attempts=GREATEST(attempts-1, 0), lease_until=NULL, worker=NULL, "
            "not_before=0 WHERE id=%s AND worker=%s AND state='running'", (job_id, worker)).rowcount == 1)

    def get(self, job_id):
        r = self._call(lambda c: c.execute(f"SELECT {','.join(COLUMNS)} FROM {T_JOBS} WHERE id=%s",
                                           (job_id,)).fetchone())
        return _row(r) if r else None

    def list(self, states=None, kinds=None, queues=None, limit=50, ids=None):
        where, p = self._where(states, kinds, queues, ids)
        q = f"SELECT {','.join(COLUMNS)} FROM {T_JOBS}{where} ORDER BY id DESC" + (" LIMIT %s" if limit else "")
        return [_row(r) for r in self._call(lambda c: c.execute(q, p + ([limit] if limit else [])).fetchall())]

    def counts(self, queues=None):
        where, p = self._where(queues=queues)
        out = {}
        for q, k, s, n in self._call(lambda c: c.execute(
                f"SELECT queue, kind, state, COUNT(*) FROM {T_JOBS}{where} GROUP BY queue, kind, state", p).fetchall()):
            out.setdefault((q, k), {})[s] = n
        return out

    def timings(self, queues=None):
        where, p = self._where(["done"], queues=queues)
        return {(q, k): (n, m, x) for q, k, n, m, x in self._call(lambda c: c.execute(
            f"SELECT queue, kind, COUNT(*), AVG(finished_at-started_at), MAX(finished_at-started_at) FROM {T_JOBS}"
            f"{where} GROUP BY queue, kind", p).fetchall())}

    def retry(self, ids=None, states=("failed",), queues=None):
        where, p = self._where(states, None, queues, ids)
        return sorted(r[0] for r in self._call(lambda c: c.execute(
            f"UPDATE {T_JOBS} SET state='queued', attempts=0, not_before=0, worker=NULL, lease_until=NULL{where} "
            "RETURNING id", p).fetchall()))

    def cancel(self, ids=None, states=("queued",), queues=None, kinds=None):
        where, p = self._where(states, kinds, queues, ids, extra=[("state IN ('queued', 'running')", [])])
        return sorted(r[0] for r in self._call(lambda c: c.execute(
            f"UPDATE {T_JOBS} SET state='cancelled', finished_at={NOW}, lease_until=NULL{where} RETURNING id",
            p).fetchall()))

    def purge(self, states=TERMINAL, older_than_s=0.0, queues=None):
        where, p = self._where(states, None, queues,
                               extra=[(f"COALESCE(finished_at, created_at) <= {NOW} - %s", [float(older_than_s)])])
        return [tuple(r) for r in self._call(lambda c: c.execute(
            f"DELETE FROM {T_JOBS}{where} RETURNING id, log_path", p).fetchall())]

    # ── workers ───────────────────────────────────────────────────────────
    def worker_seen(self, worker, host, pid, slots, queue, state):
        self._call(lambda c: c.execute(
            f"INSERT INTO {T_WORKERS} (id, host, pid, slots, queue, started_at, last_seen, state) "
            f"VALUES (%s,%s,%s,%s,%s,{NOW},{NOW},%s) ON CONFLICT (id) DO UPDATE SET last_seen=excluded.last_seen, "
            "state=excluded.state", (worker, host, pid, slots, queue, state)))

    def workers(self):
        cols = ("id", "host", "pid", "slots", "queue", "started_at", "last_seen", "state")
        return [dict(zip(cols, r)) for r in self._call(lambda c: c.execute(
            f"SELECT {','.join(cols)} FROM {T_WORKERS} ORDER BY started_at DESC").fetchall())]

    def request_stop(self, value=True):
        self._call(lambda c: c.execute(
            f"INSERT INTO {T_CONTROL} (key, value) VALUES ('stop', CASE WHEN %s THEN ({NOW})::text ELSE '0' END) "
            "ON CONFLICT (key) DO UPDATE SET value=excluded.value", (bool(value),)))

    def stop_requested(self, since=0.0):
        r = self._call(lambda c: c.execute(f"SELECT value FROM {T_CONTROL} WHERE key='stop'").fetchone())
        return bool(r) and float(r[0]) > since

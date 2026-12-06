"""The job queue (crop_engine/jobs): atomic claims across processes, two workers, dedupe, retry with backoff, the
time limit, cancelling, and recovery from a dead worker by its expired lease; synthetic jobs (crop_engine/jobs/demo.py)
only. python -m pytest crop_engine/tests/test_jobs.py"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from crop_engine import proc
from crop_engine.jobs import backend as B
from crop_engine.jobs import job, run_batch
from crop_engine.jobs.__main__ import main as cli
from crop_engine.jobs.worker import Worker

ROOT = Path(__file__).resolve().parents[2]


def _env():
    return {**os.environ, "PYTHONPATH": str(ROOT)}


@pytest.fixture
def db(tmp_path):
    return tmp_path / "queue.db"


def _quiet(*_):
    pass


def _worker(b, **kw):
    kw.setdefault("poll_s", 0.1)
    kw.setdefault("exit_when_empty", True)
    return Worker(b, log=_quiet, **kw)


def test_dedupe_key_queues_work_once_and_requeues_a_failed_one(db):
    b = B.SQLiteBackend(db)
    (i, s1), = b.submit([job("demo.echo", {"x": 1}, dedupe_key="k")])
    (j, s2), = b.submit([job("demo.echo", {"x": 1}, dedupe_key="k")])
    assert (s1, s2) == ("new", "duplicate") and i == j
    got = b.claim("w", "h", 60)
    assert b.fail(got["id"], "w", "boom", retry=False) == "failed"
    (k, s3), = b.submit([job("demo.echo", {"x": 2}, dedupe_key="k")])
    assert (k, s3) == (i, "requeued")
    again = b.get(i)
    assert again["state"] == "queued" and again["attempts"] == 0 and again["args"] == {"x": 2}
    with pytest.raises(KeyError):
        job("no.such.kind")


def test_priority_then_age(db):
    b = B.SQLiteBackend(db)
    b.submit([job("demo.echo", {"n": 1}), job("demo.echo", {"n": 2}, priority=5), job("demo.echo", {"n": 3})])
    order = [b.claim("w", "h", 60)["args"]["n"] for _ in range(3)]
    assert order == [2, 1, 3] and b.claim("w", "h", 60) is None


CLAIMER = """
import json, sys
from crop_engine.jobs.backend import SQLiteBackend
b = SQLiteBackend(sys.argv[1])
got = []
while True:
    j = b.claim(sys.argv[2], "h", 60)
    if j is None:
        break
    got.append(j["id"])
    b.finish(j["id"], sys.argv[2], None)
print(json.dumps(got))
"""


def test_claims_are_atomic_across_processes(db, tmp_path):
    b = B.SQLiteBackend(db)
    b.submit([job("demo.echo", {"n": n}) for n in range(150)])
    script = tmp_path / "claim.py"
    script.write_text(CLAIMER)
    ps = [subprocess.Popen([sys.executable, str(script), str(db), f"w{k}"], stdout=subprocess.PIPE, text=True, env=_env())
          for k in range(4)]
    got = [json.loads(p.communicate(timeout=120)[0].strip().splitlines()[-1]) for p in ps]
    every = [i for g in got for i in g]
    assert len(every) == 150 and len(set(every)) == 150                  # each job claimed by exactly one process
    assert all(j["state"] == "done" and j["attempts"] == 1 for j in b.list(limit=None))


def test_two_worker_processes_run_every_job_exactly_once(db, tmp_path):
    b = B.SQLiteBackend(db)
    out = tmp_path / "ran.jsonl"
    b.submit([job("demo.write", {"path": str(out), "value": n, "seconds": 0.3}) for n in range(8)])
    cmd = [sys.executable, "-m", "crop_engine.jobs", "--db", str(db), "worker", "--n", "2", "--exit-when-empty",
           "--poll", "0.1"]
    t0 = time.time()
    ps = [subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=_env(), cwd=str(ROOT))
          for _ in range(2)]
    for p in ps:
        p.communicate(timeout=180)
        assert p.returncode == 0
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    assert sorted(x["value"] for x in lines) == list(range(8))
    jobs = b.list(limit=None)
    assert all(j["state"] == "done" and j["attempts"] == 1 for j in jobs)
    assert len({j["worker"] for j in jobs}) == 2                         # both workers took jobs
    assert len(b.workers()) == 2 and all(w["state"] == "stopped" for w in b.workers())
    assert time.time() - t0 < 120


def test_retry_with_backoff(db):
    b = B.SQLiteBackend(db)
    (i, _), = b.submit([job("demo.flaky", {"fail_times": 2}, backoff_s=0.4, max_attempts=3)])
    j = b.claim("w", "h", 60)
    t = time.time()
    assert b.fail(i, "w", "first") == "queued"
    nb = b.get(i)["not_before"]
    assert 0.3 < nb - t < 0.6                                            # base
    assert b.claim("w", "h", 60) is None                                 # not before its backoff
    time.sleep(nb - time.time() + 0.05)
    j = b.claim("w", "h", 60)
    t = time.time()
    assert j["attempts"] == 2 and b.fail(i, "w", "second") == "queued"
    assert 0.7 < b.get(i)["not_before"] - t < 1.0                        # doubled
    _worker(b, n=1).run(install_signals=False)                          # waits for the backoff, then attempt 3
    j = b.get(i)
    assert j["state"] == "done" and j["attempts"] == 3 and j["result"] == {"attempt": 3}


def test_a_job_that_always_fails_ends_failed_with_its_error(db):
    b = B.SQLiteBackend(db)
    (i, _), = b.submit([job("demo.fail", {"message": "no soil here"}, backoff_s=0.05, max_attempts=2)])
    (c, _), = b.submit([job("demo.crash", {}, max_attempts=1)])
    _worker(b, n=2).run(install_signals=False)
    j = b.get(i)
    assert j["state"] == "failed" and j["attempts"] == 2 and "no soil here" in j["error"]
    k = b.get(c)
    assert k["state"] == "failed" and "exit code 3" in k["error"]


def _alive(pid):
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def test_time_limit_stops_the_job_and_everything_it_started(db, tmp_path):
    b = B.SQLiteBackend(db)
    (i, _), = b.submit([job("demo.sleep", {"seconds": 60}, timeout_s=1.0, max_attempts=1)])
    t0 = time.time()
    _worker(b, n=1).run(install_signals=False)
    j = b.get(i)
    assert j["state"] == "failed" and "time limit" in j["error"] and time.time() - t0 < 30
    log = Path(j["log_path"]).read_text()
    assert "attempt 1: start" in log


def test_cancel_a_running_job(db):
    b = B.SQLiteBackend(db)
    (i, _), = b.submit([job("demo.sleep", {"seconds": 60})])
    w = _worker(b, n=1, lease_s=0.8)
    th = threading.Thread(target=w.run, kwargs={"install_signals": False})
    th.start()
    for _ in range(200):
        if b.get(i)["state"] == "running":
            break
        time.sleep(0.05)
    b.cancel([i], ["running"])
    th.join(timeout=30)
    assert not th.is_alive() and b.get(i)["state"] == "cancelled"


def test_a_dead_worker_s_job_is_recovered_when_its_lease_expires(db):
    b = B.SQLiteBackend(db)
    (i, _), = b.submit([job("demo.sleep", {"seconds": 0.2}, backoff_s=0.0)])
    # a worker that died holding the job: claimed, never heartbeating
    assert b.claim("dead-worker", "elsewhere", lease_s=0.3)["id"] == i
    assert b.claim("other", "h", 60) is None                             # still leased
    time.sleep(0.4)
    _worker(b, n=1).run(install_signals=False)
    j = b.get(i)
    assert j["state"] == "done" and j["attempts"] == 2 and j["worker"] != "dead-worker"


def test_killing_a_worker_process_then_another_worker_finishes_its_job(db, tmp_path):
    b = B.SQLiteBackend(db)
    out = tmp_path / "ran.jsonl"
    (i, _), = b.submit([job("demo.write", {"path": str(out), "value": 1, "seconds": 3}, backoff_s=0.0)])
    cmd = [sys.executable, "-m", "crop_engine.jobs", "--db", str(db), "worker", "--n", "1", "--lease", "1",
           "--poll", "0.1"]
    p, handle = proc.start(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_env(), cwd=str(ROOT))
    try:
        for _ in range(300):
            if b.get(i)["state"] == "running":
                break
            time.sleep(0.05)
        assert b.get(i)["state"] == "running"
        time.sleep(0.5)
        proc.stop(p, handle)                                             # the worker (and, on Windows, its child) dies
    finally:
        proc.release(handle)
    time.sleep(1.2)                                                      # its lease expires
    _worker(b, n=1).run(install_signals=False)
    j = b.get(i)
    assert j["state"] == "done" and j["attempts"] == 2
    if os.name == "nt":                                                  # the first attempt was killed with its worker
        assert len(out.read_text().splitlines()) == 1


def test_cli_run_and_status(db, tmp_path, capsys):
    f = tmp_path / "batch.jsonl"
    f.write_text("\n".join(json.dumps({"kind": "demo.echo", "args": {"n": n}, "dedupe_key": f"e{n}"}) for n in range(3)))
    assert cli(["--db", str(db), "run", "--file", str(f), "--n", "2"]) == 0
    assert cli(["--db", str(db), "submit", "--file", str(f)]) == 0      # all three are duplicates
    assert cli(["--db", str(db), "status"]) == 0
    out = capsys.readouterr().out
    assert "3/3 done" in out and "0 new, 3 already queued or done" in out
    assert cli(["--db", str(db), "purge"]) == 0
    assert B.SQLiteBackend(db).list(limit=None) == []


def test_run_batch_returns_the_jobs(db):
    res = run_batch([job("demo.echo", {"n": n}) for n in range(2)], n=2, db=db, log=_quiet, poll_s=0.1)
    assert sorted(j["result"]["n"] for j in res.values()) == [0, 1]


def test_run_batch_returns_at_a_stop_request_with_the_rest_queued(db):
    # a stopped worker must not leave run_batch waiting for jobs nobody runs (regional runs paused for the nightly
    # update hung there)
    b = B.SQLiteBackend(db)
    out = {}
    th = threading.Thread(target=lambda: out.update(res=run_batch(
        [job("demo.sleep", {"seconds": 1, "value": n}) for n in range(3)], n=1, backend=b, log=_quiet, poll_s=0.1)))
    th.start()
    for _ in range(400):
        if any(j["state"] == "running" for j in b.list(limit=None)):
            break
        time.sleep(0.05)
    b.request_stop()
    th.join(timeout=30)
    assert not th.is_alive()
    states = sorted(j["state"] for j in out["res"].values())
    assert states == ["done", "queued", "queued"]


def test_postgres_backend_is_a_clear_stub():
    with pytest.raises(NotImplementedError):
        B.open_backend(dsn="postgresql://nowhere/jobs")

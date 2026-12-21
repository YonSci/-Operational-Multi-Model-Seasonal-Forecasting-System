"""Synthetic jobs: for the tests (crop_engine/tests/test_jobs.py) and for trying a queue by hand."""
import contextlib
import json
import os
import time
from pathlib import Path

from crop_engine.jobs import context


def echo(**kw):
    return kw


def sleep(seconds=1.0, value=None):
    time.sleep(float(seconds))
    return {"slept": seconds, "value": value, "pid": os.getpid()}


def flaky(fail_times=1):
    """Fails on its first fail_times attempts, then succeeds."""
    a = context.current.attempt if context.current else 1
    if a <= int(fail_times):
        raise RuntimeError(f"flaky: attempt {a} fails")
    return {"attempt": a}


def fail(message="always fails"):
    raise RuntimeError(message)


def crash(code=3):
    """The process dies without a word (as one killed by the OS)."""
    os._exit(int(code))


@contextlib.contextmanager
def _locked(path):
    """An exclusive lock on path + ".lock" across processes, released by the OS if the process dies."""
    with open(f"{path}.lock", "a+b") as f:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            while True:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)       # (gives up after 10 s: try again)
                    break
                except OSError:
                    pass
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)


def write(path, value, seconds=0.0):
    """Append a line to a file (after `seconds`): the tests count how often a job really ran. Under a lock: on Windows
    an append is a seek to the end and a write, so two jobs appending at once could overwrite each other's line or
    leave half of one (test_three_worker_processes_share_one_queue_and_no_job_runs_twice failed about 1 run in 10)."""
    time.sleep(float(seconds))
    p = Path(path)
    with _locked(p), open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps({"value": value, "pid": os.getpid(), "t": time.time()}) + "\n")
    return str(p)

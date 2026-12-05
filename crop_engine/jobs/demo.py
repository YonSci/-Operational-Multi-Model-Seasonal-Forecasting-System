"""Synthetic jobs: for the tests (crop_engine/tests/test_jobs.py) and for trying a queue by hand."""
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


def write(path, value, seconds=0.0):
    """Append a line to a file (after `seconds`): the tests count how often a job really ran."""
    time.sleep(float(seconds))
    p = Path(path)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps({"value": value, "pid": os.getpid(), "t": time.time()}) + "\n")
    return str(p)

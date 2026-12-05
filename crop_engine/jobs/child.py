"""
One attempt of one job, in its own process (started by the worker, crop_engine/jobs/worker.py):
  python -m crop_engine.jobs.child <spec.json>
spec: {"kind", "target", "args", "job_id", "attempt", "result_path"}. The function's return value is written to
result_path as {"ok": true, "result": ...}; an exception as {"ok": false, "error": traceback}. Exit code 0 / 1.
"""
import importlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

from crop_engine.jobs import context


def _write(path, obj):
    tmp = Path(str(path) + ".part")
    tmp.write_text(json.dumps(obj), encoding="utf-8")
    os.replace(tmp, path)


def _die_with_parent():
    """Linux: this process is killed when its worker dies (Windows: the worker's kill-on-close job does it)."""
    if sys.platform.startswith("linux"):
        try:
            import ctypes
            import signal
            ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, int(signal.SIGKILL))      # PR_SET_PDEATHSIG
        except Exception:
            pass


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    _die_with_parent()
    spec = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    context.current = context.JobContext(spec["job_id"], spec["kind"], spec["attempt"], Path(spec["result_path"]).parent)
    t0 = time.time()
    print(f"job {spec['job_id']} ({spec['kind']}) attempt {spec['attempt']}: start", flush=True)
    try:
        mod, _, fn = spec["target"].partition(":")
        func = getattr(importlib.import_module(mod), fn)
        result = func(**spec.get("args", {}))
        json.dumps(result)                                               # fails here, not in the worker
    except BaseException:
        err = traceback.format_exc()
        print(err, file=sys.stderr, flush=True)
        _write(spec["result_path"], {"ok": False, "error": err[-4000:]})
        return 1
    _write(spec["result_path"], {"ok": True, "result": result})
    print(f"job {spec['job_id']}: done in {time.time() - t0:.1f} s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

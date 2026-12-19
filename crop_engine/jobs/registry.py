"""
Job kinds: a name → the function that runs it ("package.module:function"). A job's args (a JSON object) are its
keyword arguments; what it returns (JSON: e.g. the path of the file it wrote) is stored as the job's result.

A kind not listed here may be given as the dotted path itself ("crop_engine.regional.runner:run_chunk"). Functions run
in a child process of the worker (crop_engine.jobs.child): they import what they need and should write their outputs
atomically (a temporary file, then os.replace), since an attempt stopped at its time limit may be run again.
"""
import importlib

KINDS = {
    # synthetic jobs for the tests and for trying the queue (crop_engine/jobs/demo.py)
    "demo.echo": "crop_engine.jobs.demo:echo",
    "demo.sleep": "crop_engine.jobs.demo:sleep",
    "demo.flaky": "crop_engine.jobs.demo:flaky",
    "demo.fail": "crop_engine.jobs.demo:fail",
    "demo.crash": "crop_engine.jobs.demo:crash",
    "demo.write": "crop_engine.jobs.demo:write",
    # regional projects (crop_engine/regional): the cells' weather, then the engines on chunks of cells
    "regional.prepare": "crop_engine.regional.prepare:prepare",
    "regional.simulate": "crop_engine.regional.runner:simulate",
}


def register(kind, target):
    """Add a kind (e.g. from a module that defines its own jobs). target: "package.module:function"."""
    if ":" not in target:
        raise ValueError(f"{target!r}: expected 'package.module:function'")
    KINDS[kind] = target


def target(kind):
    """The "module:function" of a kind (a registered name, or the dotted path itself)."""
    if kind in KINDS:
        return KINDS[kind]
    if ":" in kind:
        return kind
    raise KeyError(f"unknown job kind {kind!r} (registered: {', '.join(sorted(KINDS))}; or give 'module:function')")


def resolve(kind):
    """The function of a kind (imports its module)."""
    mod, _, fn = target(kind).partition(":")
    return getattr(importlib.import_module(mod), fn)

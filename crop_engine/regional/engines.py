"""
Crop engines a regional project can name: each runs one task (one cell's weather and sowing, every member) and returns
the members' outcomes, as crop_engine/adapters do. AquaCrop and DSSAT are registered; another engine is added by name
(register("apsim", Engine("apsim", "crop_engine.adapters.apsim_adapter:simulate", needs_met=True, ...))) or named in a
project by its dotted path ("package.module:function").

An engine says whether it needs the cells' radiation, humidity and wind (needs_met), which of the project's varieties it
grows (varieties: a function of {key: variety} → keys; DSSAT: those with a DSSAT cultivar, DSSAT installed) and what
its tasks carry besides the common keys (extra: DSSAT grows the water-limited crop, potential=False, as grid.py).
"""
import importlib
from dataclasses import dataclass, field


def _all(varieties):
    return list(varieties)


def _dssat_varieties(varieties):
    from crop_engine import run_outlook as ro
    return ro.dssat_varieties(varieties)


@dataclass
class Engine:
    name: str
    simulate: str                            # "package.module:function": task → [outcome per member]
    needs_met: bool = False
    varieties: object = _all
    extra: dict = field(default_factory=dict)
    met_extra: dict = field(default_factory=dict)   # observed-season tasks only (compare_engines.tasks_for's keys)

    def function(self):
        mod, _, fn = self.simulate.partition(":")
        return getattr(importlib.import_module(mod), fn)


ENGINES = {
    "aquacrop": Engine("aquacrop", "crop_engine.adapters.aquacrop_adapter:simulate"),
    "dssat": Engine("dssat", "crop_engine.adapters.dssat_adapter:simulate", needs_met=True, varieties=_dssat_varieties,
                    extra={"potential": False}, met_extra={"water_balance": "cwb"}),
}


def register(name, engine):
    ENGINES[name] = engine


def get(name):
    if name in ENGINES:
        return ENGINES[name]
    if ":" in name:                                                      # a dotted path: needs met, grows every variety
        return Engine(name, name, needs_met=True)
    raise KeyError(f"unknown engine {name!r} (registered: {', '.join(sorted(ENGINES))}; or 'package.module:function')")

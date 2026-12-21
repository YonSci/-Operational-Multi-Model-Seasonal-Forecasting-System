"""
A regional project (projects/*.yaml): region and units, grid and crop mask, crops, engines, season and sowing rule,
weather (observed years, hindcast, outlook), aggregation and outputs. load() validates it into a Project.
"""
import copy
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import yaml

PROJECTS = Path(__file__).with_name("projects")
CODE_ROOT = Path(__file__).resolve().parents[2]
MAPSPAM_CROPS = {"maiz": "maize", "sorg": "sorghum", "bean": "bean"}       # yields.statistics.SPAM_CROPS
MODES = ("normal", "hindcast", "outlook")


@dataclass
class Project:
    name: str
    raw: dict
    units: list = None                      # None: every county
    mapspam_crop: str = "maiz"
    min_ha: float = 300.0
    varieties: list = field(default_factory=list)
    engines: list = field(default_factory=list)
    rules: list = field(default_factory=list)
    normal_years: tuple = (1993, 2025)
    hindcast_years: tuple = (1993, 2016)
    hindcast_temperature: str = "climatology"
    reported: dict = field(default_factory=dict)
    out: Path = None
    chunk_cells: int = 25

    def years(self, mode):
        a, b = self.normal_years if mode == "normal" else self.hindcast_years
        return list(range(int(a), int(b) + 1))

    def digest(self):
        """What the simulations depend on: the cells (units, crop mask), the varieties, the sowing rules, the past
        forecasts and their temperature, and the files that set the crops (varieties.yaml, dssat_cultivars.yaml, the
        AquaCrop and DSSAT adapters, the sowing code). Not the years (a part is one year), the engines (a part is one
        engine), the output folder or the chunking: a part made under another digest is not reused."""
        from crop_engine import config as C
        mask = self.raw["grid"].get("crop_mask", {})
        keep = {"units": self.units, "crop": self.mapspam_crop, "technology": mask.get("technology", "rainfed"),
                "min_ha": self.min_ha, "varieties": self.varieties, "rules": self.rules,
                "hindcast": {k: self.raw["weather"].get("hindcast", {}).get(k) for k in ("forecast", "temperature")}}
        h = hashlib.sha1(json.dumps(keep, sort_keys=True).encode())
        root = Path(__file__).resolve().parents[1]
        for f in (C.VARIETIES_FILE, root / "dssat_cultivars.yaml", root / "adapters" / "aquacrop_adapter.py",
                  root / "adapters" / "dssat_adapter.py", root / "scenarios" / "planting.py"):
            if f.exists():
                h.update(f.read_bytes())
        return h.hexdigest()[:12]


def _fail(path, msg):
    raise ValueError(f"{path}: {msg}")


def resolve_path(p):
    """A project file: a path, or a name of projects/ (kenya_sr_maize)."""
    p = Path(p)
    if p.exists():
        return p
    q = PROJECTS / (p.name if p.suffix else f"{p.name}.yaml")
    if q.exists():
        return q
    raise FileNotFoundError(f"no project {p} (nor {q})")


def load(path, overrides=None):
    """The project of a YAML file (or a dict), with overrides {"units": [...], "years": (a, b), "engines": [...],
    "out": dir, "min_ha": x} applied."""
    from crop_engine import config as C
    from crop_engine.regional import engines as E
    if isinstance(path, dict):
        raw, where = copy.deepcopy(path), "<dict>"
    else:
        where = resolve_path(path)
        raw = yaml.safe_load(Path(where).read_text(encoding="utf-8"))
    o = overrides or {}
    for key in ("name", "region", "grid", "crops", "engines", "season", "weather", "aggregation"):
        if key not in raw:
            _fail(where, f"missing '{key}'")
    if raw["region"].get("country", "KE") != "KE":
        _fail(where, "only Kenya (KE) is set up: HarvestStat's Kenyan counties and the Kenya analysis grid")
    mask = raw["grid"].get("crop_mask", {})
    if float(raw["grid"].get("cell_deg", 0.25)) != 0.25:
        _fail(where, "cell_deg must be 0.25 (the analysis grid)")
    if mask.get("source", "mapspam2020") != "mapspam2020":
        _fail(where, "crop_mask.source: only mapspam2020")
    if mask.get("technology", "rainfed") != "rainfed":
        _fail(where, "crop_mask.technology: only rainfed (the crop engine's crops are rainfed)")
    crop = mask.get("crop", "maiz")
    if crop not in MAPSPAM_CROPS:
        _fail(where, f"crop_mask.crop {crop!r}: one of {', '.join(MAPSPAM_CROPS)}")
    vks = [c["variety"] if isinstance(c, dict) else c for c in raw["crops"]]
    known = yaml.safe_load(C.VARIETIES_FILE.read_text(encoding="utf-8"))["varieties"]
    for vk in vks:
        if vk not in known:
            _fail(where, f"variety {vk!r} is not in varieties.yaml")
    engines = list(o.get("engines") or raw["engines"])
    for e in engines:
        try:
            E.get(e)
        except KeyError as exc:
            _fail(where, str(exc))
    rules = list(raw["season"].get("sowing") or ["fao-agricultural"])
    for rk in rules:
        if rk not in C.PLANTING_RULES:
            _fail(where, f"sowing rule {rk!r}: one of {', '.join(C.PLANTING_RULES)}")
    if raw["aggregation"].get("weights", "crop_area") != "crop_area" or raw["aggregation"].get("units", "county") != "county":
        _fail(where, "aggregation: only county units weighted by crop area")
    units = o.get("units") or raw["region"].get("units", "all")
    units = None if units in ("all", ["all"]) else ([units] if isinstance(units, str) else list(units))
    w = raw["weather"]
    hc = w.get("hindcast", {})
    temp = hc.get("temperature", "climatology")
    if temp not in ("climatology", "seas5"):
        _fail(where, "weather.hindcast.temperature: climatology or seas5")
    if o.get("normal_from"):
        w = {**w, "normal_from": o["normal_from"]}
        raw = {**raw, "weather": w}
    if w.get("normal_from", "simulate") not in ("operational", "simulate"):
        _fail(where, "weather.normal_from: operational or simulate")
    outs = raw.get("outputs", {})
    out = Path(o.get("out") or outs.get("dir") or f"outputs/regional/{raw['name']}")
    if not out.is_absolute():
        out = CODE_ROOT / out
    years = tuple(o["years"]) if o.get("years") else None
    p = Project(name=raw["name"], raw=raw, units=units, mapspam_crop=crop,
                min_ha=float(o.get("min_ha") or mask.get("min_ha", 300)), varieties=vks, engines=engines, rules=rules,
                normal_years=tuple(w.get("normal_years", (1993, 2025))),
                hindcast_years=years or tuple(hc.get("years", (1993, 2016))), hindcast_temperature=temp,
                reported=raw["aggregation"].get("reported", {}), out=out,
                chunk_cells=int(o.get("chunk_cells") or outs.get("chunk_cells", 25)))
    # the effective configuration (units, engines, mask) enters the digest
    p.raw = {**raw, "region": {**raw["region"], "units": units or "all"}, "engines": engines,
             "grid": {**raw["grid"], "crop_mask": {**mask, "min_ha": p.min_ha}}}
    return p

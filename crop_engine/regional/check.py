"""
Check that a regional project's parts are what grid.py's and hindcast.py's own code paths give for the same cells
today (nothing is written): the normal against run_outlook.benchmark (grid.benchmark's call) and grid.dssat_benchmark's
DSSAT tasks, one hindcast year against crop_engine.hindcast.simulate and the outlook against grid.seasonal_run (when
the project has them). Every member season is compared on its status,
sowing and harvest dates, yield and number of sowings. Maize projects (grid.py's variety and rule).

  python -m crop_engine.regional.check <project out folder> <county> <hindcast year>
  (5 December 2026, Taita Taveta's 13 cells: normal 2005-2016 156/156 and 156/156, hindcast 2015 325/325,
   outlook of 30 Nov 325/325 identical)
"""
import json
import sys
import time
from pathlib import Path

KEYS = ("status", "planting", "harvest", "yield_t_ha", "sowings")


def _parts(out, mode, eng):
    d = {}
    for f in (out / "parts" / mode / eng).glob("*/*.json"):
        j = json.loads(f.read_text(encoding="utf-8"))
        for cid, v in j["cells"].items():
            d.setdefault(cid, {})[str(j["year"])] = v["maize_early"]["fao-agricultural"]
    return d


def _report(name, ref, mine):
    n = same = 0
    bad = []
    for cid, ys in mine.items():
        for y, ms in ys.items():
            if y not in ref.get(cid, {}):
                continue
            for a, b in zip(ms, ref[cid][y]):
                n += 1
                if all(a.get(k) == b.get(k) for k in KEYS):
                    same += 1
                else:
                    bad.append((cid, y, {k: (a.get(k), b.get(k)) for k in KEYS if a.get(k) != b.get(k)}))
    print(f"{name}: {same}/{n} identical (status, sowing date, harvest date, yield, sowings)", flush=True)
    for b in bad[:3]:
        print("   ", b)
    return same == n


def main(argv=None):
    from crop_engine import compare_engines as ce
    from crop_engine import config as C
    from crop_engine import grid as G
    from crop_engine import hindcast as H
    from crop_engine import run_outlook as ro
    argv = sys.argv[1:] if argv is None else argv
    out, county, hy = Path(argv[0]), argv[1], int(argv[2])
    t0 = time.time()
    inp, soils, _ = G.inputs(G.crop_cells([county], G.MIN_HA), refresh=False, with_met=True)
    _, vs = ro.load_varieties(G.VARIETIES)
    rep = [(s, [s.id]) for s in inp.sites]
    ok = True
    b = ro.benchmark(inp, rep, vs, G.RULES, soils, 2)
    ok &= _report("normal aquacrop vs run_outlook.benchmark",
                  {c: {y: [m] for y, m in v["maize_early"]["fao-agricultural"]["years"].items()} for c, v in b.items()},
                  _parts(out, "normal", "aquacrop"))
    use = {vk: vs[vk] for vk in ro.dssat_varieties(dict(vs))}
    if use:
        tasks, keys = ce.tasks_for(inp, list(range(C.HIST_YEARS[0], C.HIST_YEARS[1] + 1)), rep, use, G.RULES, soils)
        res = ro.run_tasks([dict(t, potential=False) for t in tasks], 2, engine="dssat")
        ref = {}
        for (cid, _, _, y), r in zip(keys, res):
            ref.setdefault(cid, {})[str(y)] = r
        ok &= _report("normal dssat vs grid.dssat_benchmark's tasks", ref, _parts(out, "normal", "dssat"))
    if (out / "parts" / "hindcast").exists():
        h = H.simulate(inp, [hy], rep, vs, G.RULES, soils, 2)
        ok &= _report(f"hindcast {hy} aquacrop vs hindcast.simulate",
                      {c: v["maize_early"]["fao-agricultural"] for c, v in h.items()}, _parts(out, "hindcast", "aquacrop"))
    if (out / "parts" / "outlook").exists() and (out / "normal_aquacrop.json").exists():
        bench = json.loads((out / "normal_aquacrop.json").read_text(encoding="utf-8"))
        members, _, meta = G.seasonal_run(inp, soils, vs, G.RULES, bench, 2)
        run = json.loads((out / "weather" / "outlook" / "run.json").read_text(encoding="utf-8"))
        if run["obs_end"] != meta["obs_end"]:
            print(f"the outlook's observations ({run['obs_end']}) are not today's ({meta['obs_end']}): run it again")
            ok = False
        else:
            ok &= _report("outlook aquacrop vs grid.seasonal_run",
                          {c: {"run": v["maize_early"]["fao-agricultural"]} for c, v in members.items()},
                          _parts(out, "outlook", "aquacrop"))
    print(f"{time.time() - t0:.0f} s")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
fetch_gefs_reforecast.py
------------------------
NOAA GEFSv12 reforecast precipitation for Kenya, for the independent validation of the GEFS 35-day runs
(scripts/validate_s2s.py). GEFSv12 is the model of NOAA's real-time GEFS since September 2020; its reforecast
(2000-2019, AWS open data, bucket noaa-gefs-retrospective, no account needed) has 11 members to day 35 on Wednesdays
(5 members to day 16 on other days).

For each year, the Wednesday 00 UTC run nearest each --starts month-day, members --members:
  Days:1-10  apcp_sfc_<init>_<mem>.grib2   0.25 deg global, 3- and 6-hour buckets: only the 6-hour buckets are read
  Days:10-35 apcp_sfc_<init>_<mem>.grib2   0.5 deg global, 6-hour accumulations
Only the GRIB messages needed are fetched (HTTP byte ranges from the .idx files, about 23 MB per member and start);
each 6-hour accumulation is put on the UTC day its period starts (as fetch_gefs_35day.py does for the real-time
archive), the Kenya box is cut out and the 0.5 deg days 11-35 are put on the 0.25 deg points by nearest neighbour.
  -> <out>/gefs_refc_<YYYYMMDD>_<member>.npz   precip (day 0..34, lat, lon) mm/day, lat, lon
A file already on disk is skipped, so an interrupted fetch resumes.

Usage:
  python scripts/fetch_gefs_reforecast.py --out outputs/gefs_reforecast
  python scripts/fetch_gefs_reforecast.py --years 2000 2019 --starts 11-01 --members c00 p01 p02 p03 p04 --threads 2
"""
import argparse
import datetime as dt
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

URL = "https://noaa-gefs-retrospective.s3.amazonaws.com/GEFSv12/reforecast/{y}/{init}/{mem}/Days%3A{part}/apcp_sfc_{init}_{mem}.grib2"
BOX = dict(s=-5.5, n=6.0, w=33.25, e=42.25)        # the Kenya 0.25 deg target grid plus one cell of margin
N_DAYS = 35
DECODE = threading.Lock()                         # ecCodes is not safe to call from several threads at once


def wednesday_near(year, md):
    """The Wednesday nearest year-md (GEFSv12 reforecast runs to day 35 on Wednesdays only)."""
    d = dt.date(year, int(md[:2]), int(md[3:]))
    off = (2 - d.weekday() + 7) % 7                       # days to the next Wednesday (weekday 2)
    return d + dt.timedelta(days=off if off <= 3 else off - 7)


def get(session, url, headers=None, tries=6, timeout=120):
    for k in range(tries):
        try:
            r = session.get(url, headers=headers or {}, timeout=timeout)
            if r.status_code in (200, 206):
                return r.content
            if r.status_code == 404:
                return None
        except Exception as exc:                                     # flaky network: retry
            if k == tries - 1:
                raise
            print(f"    retry {k + 1}: {type(exc).__name__}", flush=True)
        time.sleep(2 * (k + 1))
    raise RuntimeError(f"failed: {url}")


def six_hour_messages(idx_text, size_hint=None):
    """[(start byte, end byte or None, hour a)] of the 6-hour accumulations a-(a+6) with a a multiple of 6."""
    rows = [ln.split(":") for ln in idx_text.strip().splitlines()]
    starts = [int(r[1]) for r in rows]
    out = []
    for i, r in enumerate(rows):
        m = re.match(r"(\d+)-(\d+) hour acc", r[5])
        if not m:
            continue
        a, b = int(m[1]), int(m[2])
        if b - a == 6 and a % 6 == 0:
            out.append((starts[i], starts[i + 1] - 1 if i + 1 < len(starts) else None, a))
    return out


def box_of(values, ni, nj, step):
    """Cut the Kenya box from a global regular grid (90 -> -90, 0 -> 360): (field (lat, lon), lat, lon)."""
    lat = 90.0 - np.arange(nj) * step
    lon = np.arange(ni) * step
    f = values.reshape(nj, ni)
    il = np.where((lat >= BOX["s"]) & (lat <= BOX["n"]))[0]
    jl = np.where((lon >= BOX["w"]) & (lon <= BOX["e"]))[0]
    return f[np.ix_(il, jl)], lat[il], lon[jl]


def fetch_one(session, init, mem, out):
    import eccodes
    y = init.year
    tag = f"{init:%Y%m%d}00"
    lat25 = np.round(np.arange(BOX["n"], BOX["s"] - 1e-9, -0.25), 3)
    lon25 = np.round(np.arange(BOX["w"], BOX["e"] + 1e-9, 0.25), 3)
    daily = np.zeros((N_DAYS, len(lat25), len(lon25)), np.float32)
    seen = np.zeros(N_DAYS, int)
    for part in ("1-10", "10-35"):
        url = URL.format(y=y, init=tag, mem=mem, part=part)
        idx = get(session, url + ".idx")
        if idx is None:
            raise RuntimeError(f"no index: {url}.idx")
        for b0, b1, a in six_hour_messages(idx.decode()):
            if a // 24 >= N_DAYS:
                continue
            raw = get(session, url, {"Range": f"bytes={b0}-{'' if b1 is None else b1}"})
            with DECODE:
                g = eccodes.codes_new_from_message(raw)
                try:
                    ni, nj = eccodes.codes_get(g, "Ni"), eccodes.codes_get(g, "Nj")
                    step = eccodes.codes_get(g, "iDirectionIncrementInDegrees")
                    f, la, lo = box_of(eccodes.codes_get_values(g), ni, nj, step)
                finally:
                    eccodes.codes_release(g)
            if step != 0.25:                                          # 0.5 deg days 11-35 -> 0.25 deg points, nearest
                ii = np.abs(la[None, :] - lat25[:, None]).argmin(1)
                jj = np.abs(lo[None, :] - lon25[:, None]).argmin(1)
                f = f[np.ix_(ii, jj)]
            daily[a // 24] += np.clip(f, 0, None).astype(np.float32)
            seen[a // 24] += 1
    if (seen != 4).any():
        raise RuntimeError(f"{tag} {mem}: 6-hour buckets per day {seen.tolist()}")
    np.savez_compressed(out, precip=daily, lat=lat25, lon=lon25, init=str(init))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent.parent / "outputs" / "gefs_reforecast")
    ap.add_argument("--years", nargs=2, type=int, default=[2000, 2019])
    ap.add_argument("--starts", nargs="+", default=["11-01"], help="month-day; the nearest Wednesday run is taken")
    ap.add_argument("--members", nargs="+", default=["c00", "p01", "p02", "p03", "p04"])
    ap.add_argument("--threads", type=int, default=2, help="downloads at once (network-bound)")
    a = ap.parse_args()
    import requests
    a.out.mkdir(parents=True, exist_ok=True)
    jobs = []
    for y in range(a.years[0], a.years[1] + 1):
        for md in a.starts:
            init = wednesday_near(y, md)
            for mem in a.members:
                p = a.out / f"gefs_refc_{init:%Y%m%d}_{mem}.npz"
                if not p.exists():
                    jobs.append((init, mem, p))
    print(f"[gefs-refc] {len(jobs)} member runs to fetch -> {a.out}", flush=True)

    def work(job):
        init, mem, p = job
        t0 = time.time()
        with requests.Session() as s:
            try:
                fetch_one(s, init, mem, p)
                print(f"[gefs-refc] {init} {mem}: {time.time() - t0:.0f} s", flush=True)
            except Exception as exc:
                print(f"[gefs-refc] {init} {mem}: failed ({type(exc).__name__}: {str(exc)[:160]})", flush=True)

    # members of the same start first, so a partial fetch still has whole ensembles for the earliest years
    with ThreadPoolExecutor(max(1, a.threads)) as ex:
        list(ex.map(work, jobs))
    print("[gefs-refc] done", flush=True)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()

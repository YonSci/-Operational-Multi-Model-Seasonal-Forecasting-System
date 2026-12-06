"""Sentinel-2 vegetation index time series for the monitoring sites and the farm boundary files, for the farm and crop
panels' time series and season anomaly.

For each place, every Sentinel-2 L2A view since 2019 (COPERNICUS/S2_SR_HARMONIZED; clouds and shadows masked with
Cloud Score+, cs_cdf >= 0.6) in which at least 60% of the place is clear: the place's mean of the twelve indices of
frontend/src/lib/sentinel2.js (NDVI EVI SAVI MSAVI GNDVI NDRE ARVI VARI NDWI(=NDMI) NBR NIRv MTVI2, same formulas and
valid ranges), on Earth Engine. Two tiles seen on the same day count as one view.

Places:
  * each site of tracker/data/sites.csv: a circle of 500 m around it, or the boundary of a farm file containing it;
  * each farm file in data/farms/ (GeoJSON or KML, any depth) not containing a site, as a place of its own.

    python scripts/s2_index_series.py [--max-minutes 25] [--out DIR] [--cache DIR] [--only kapiti]

-> tracker/data/s2/index.json (the places) and tracker/data/s2/<id>.csv (date, clear share, the twelve means).
The views of each place are kept in data/s2/<id>.json and only the last LOOKBACK days are asked for again; a place
whose outline changed is computed afresh (about a minute per year of views for a farm of 10,000 ha). Each year is
saved when done, so a run stopped by the time limit goes on from there the next day. Needs the Earth Engine project
of realtime_rain.py (EE_PROJECT or ~/.config/earthengine/project.txt)."""
import argparse
import datetime as dt
import hashlib
import json
import math
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "scripts"))
SITES = BASE / "frontend" / "public" / "tracker" / "data" / "sites.csv"
FARMS = BASE / "data" / "farms"
OUT = BASE / "frontend" / "public" / "tracker" / "data" / "s2"
CACHE = BASE / "data" / "s2"
FIRST = dt.date(2019, 1, 1)          # Sentinel-2 L2A covers Kenya from December 2018
LOOKBACK = 20                        # days asked for again each night (late and reprocessed views)
CS_MIN = 0.6                         # Cloud Score+ cs_cdf: clear above
CLEAR_MIN = 0.6                      # share of the place clear for a view to count (as lib/sentinel2.js)
RADIUS = 500                         # m: a site without a farm file
KEYS = ["ndvi", "evi", "savi", "msavi", "gndvi", "ndre", "arvi", "vari", "ndmi", "nbr", "nirv", "mtvi2"]


def log(msg):
    print(f"[{dt.datetime.now():%H:%M:%S}] s2 series: {msg}", flush=True)


def slug(s):
    return re.sub(r"[^a-z0-9]+", "_", str(s).lower()).strip("_")


# -- Places ------------------------------------------------------------------------------------------------------------
def ring_area_ha(ring):
    """area of a lon/lat ring (spherical excess, small-polygon form), ha"""
    R = 6371008.8
    a = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        a += math.radians(x2 - x1) * (2 + math.sin(math.radians(y1)) + math.sin(math.radians(y2)))
    return abs(a) * R * R / 2 / 1e4


def in_ring(x, y, ring):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def polygons(g):
    return [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"] if g["type"] == "MultiPolygon" else []


def read_farm_file(p):
    """[(name, geometry)] of the polygons in a GeoJSON or KML file"""
    out = []
    if p.suffix.lower() in (".geojson", ".json"):
        j = json.loads(p.read_text(encoding="utf-8"))
        feats = j.get("features", []) if j.get("type") == "FeatureCollection" else [j] if j.get("type") == "Feature" else \
            [{"geometry": j, "properties": {}}]
        for f in feats:
            g = f.get("geometry") or {}
            if g.get("type") in ("Polygon", "MultiPolygon"):
                out.append(((f.get("properties") or {}).get("name") or p.stem, g))
    elif p.suffix.lower() == ".kml":
        ns = {"k": "http://www.opengis.net/kml/2.2"}
        root = ET.parse(p).getroot()
        for pm in root.iter("{http://www.opengis.net/kml/2.2}Placemark"):
            rings = []
            for poly in pm.iter("{http://www.opengis.net/kml/2.2}Polygon"):
                c = poly.find("k:outerBoundaryIs/k:LinearRing/k:coordinates", ns)
                if c is not None and c.text:
                    rings.append([[[float(v) for v in t.split(",")[:2]] for t in c.text.split()]])
            if rings:
                nm = pm.find("k:name", ns)
                g = {"type": "Polygon", "coordinates": rings[0]} if len(rings) == 1 else {"type": "MultiPolygon", "coordinates": rings}
                out.append((nm.text.strip() if nm is not None and nm.text else p.stem, g))
    return out


def circle(lat, lon, r=RADIUS, n=48):
    dlat = r / 111195
    dlon = r / (111195 * math.cos(math.radians(lat)))
    ring = [[round(lon + dlon * math.cos(2 * math.pi * k / n), 6), round(lat + dlat * math.sin(2 * math.pi * k / n), 6)] for k in range(n)]
    return {"type": "Polygon", "coordinates": [ring + [ring[0]]]}


def places(farm_dir=FARMS):
    sites = pd.read_csv(SITES, usecols=["site", "lat", "lon"])
    farms = []
    for p in sorted(farm_dir.rglob("*")) if farm_dir.exists() else []:
        if p.suffix.lower() in (".geojson", ".json", ".kml"):
            try:
                farms += [(n, g, p) for n, g in read_farm_file(p)]
            except Exception as e:  # noqa: BLE001 -- a bad file must not stop the others
                log(f"{p.name}: could not be read ({e})")
    # the same outline in two files (GeoJSON and KML of one farm) counts once
    seen, uniq = set(), []
    for n, g, p in farms:
        k = (round(sum(ring_area_ha(pl[0]) for pl in polygons(g))), round(polygons(g)[0][0][0][0], 3), round(polygons(g)[0][0][0][1], 3))
        if k not in seen:
            seen.add(k)
            uniq.append((n, g, p))
    rel = lambda p: p.as_posix().split("data/farms/")[-1]
    used, out = set(), []
    for s in sites.itertuples():
        i = next((i for i, (_, g, _) in enumerate(uniq) if any(in_ring(s.lon, s.lat, pl[0]) for pl in polygons(g))), None)
        if i is not None:
            used.add(i)
            out.append({"id": slug(s.site), "name": s.site, "kind": "site", "lat": s.lat, "lon": s.lon, "shape": "boundary",
                        "source": rel(uniq[i][2]), "geometry": uniq[i][1]})
        else:
            out.append({"id": slug(s.site), "name": s.site, "kind": "site", "lat": s.lat, "lon": s.lon, "shape": f"circle {RADIUS} m",
                        "geometry": circle(s.lat, s.lon)})
    for i, (n, g, p) in enumerate(uniq):
        if i in used:
            continue
        xs = [x for pl in polygons(g) for x, _ in pl[0]]
        ys = [y for pl in polygons(g) for _, y in pl[0]]
        out.append({"id": "farm_" + slug(n), "name": n, "kind": "farm", "lat": (min(ys) + max(ys)) / 2, "lon": (min(xs) + max(xs)) / 2,
                    "shape": "boundary", "source": rel(p), "geometry": g})
    for o in out:
        pl = polygons(o["geometry"])
        o["area_ha"] = round(sum(ring_area_ha(p[0][:-1] if p[0][0] == p[0][-1] else p[0]) for p in pl), 1)
        xs = [x for p in pl for x, _ in p[0]]
        ys = [y for p in pl for _, y in p[0]]
        o["bbox"] = [round(min(xs), 5), round(min(ys), 5), round(max(xs), 5), round(max(ys), 5)]
        o["hash"] = hashlib.sha1(json.dumps(o["geometry"], sort_keys=True).encode()).hexdigest()[:12]
    return out


# -- Earth Engine ------------------------------------------------------------------------------------------------------
def ee_init():
    import ee
    import realtime_rain as rr
    proj = rr.ee_project()
    ee.Initialize(project=proj) if proj else ee.Initialize()
    return ee


def scale_for(ha):
    """m: about 3,000-15,000 pixels per view whatever the size (10 m for a small farm)"""
    for s in (10, 20, 30, 40, 60, 80):
        if ha * 1e4 / (s * s) <= 150_000:
            return s
    return 100


def views(ee, geom, start, end, scale):
    """[{date, clear, cover, ndvi..mtvi2}] per Sentinel-2 image over the place in [start, end)"""
    g = ee.Geometry(geom)
    cs = ee.ImageCollection("GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED")
    col = (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterBounds(g).filterDate(start, end)
           .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 95)).linkCollection(cs, ["cs_cdf"]))

    def one(im):
        s = im.select(["B2", "B3", "B4", "B5", "B8", "B11", "B12"]).divide(10000)
        B, G, R, RE, N, S1, S2 = (s.select(b) for b in ["B2", "B3", "B4", "B5", "B8", "B11", "B12"])
        valid = im.select("B8").mask().And(R.gte(0)).And(N.gte(0)).And(N.add(R).gt(0))
        clear = valid.And(im.select("cs_cdf").gte(CS_MIN))

        def rng(x, lo=-1, hi=1):
            return x.updateMask(x.gte(lo).And(x.lte(hi)))

        def nd(a, b):
            return a.subtract(b).divide(a.add(b))
        ndvi = nd(N, R)
        m = N.multiply(2).add(1).pow(2).subtract(N.subtract(R).multiply(8))
        mt = N.multiply(2).add(1).pow(2).subtract(N.multiply(6).subtract(R.sqrt().multiply(5))).subtract(0.5)
        rb = R.multiply(2).subtract(B)
        vd = G.add(R).subtract(B)
        idx = [
            ndvi,
            rng(N.subtract(R).multiply(2.5).divide(N.add(R.multiply(6)).subtract(B.multiply(7.5)).add(1)), -1, 1.5),
            rng(N.subtract(R).multiply(1.5).divide(N.add(R).add(0.5)), -1.5, 1.5),
            rng(N.multiply(2).add(1).subtract(m.updateMask(m.gte(0)).sqrt()).divide(2)),
            nd(N, G),
            nd(N, RE),
            rng(N.subtract(rb).divide(N.add(rb)).updateMask(N.add(rb).gt(0))),
            rng(G.subtract(R).divide(vd).updateMask(vd.abs().gt(0.01))),
            nd(N, S1),
            nd(N, S2),
            rng(ndvi.multiply(N)),
            rng(N.subtract(G).multiply(1.2).subtract(R.subtract(G).multiply(2.5)).multiply(1.5)
                .divide(mt.updateMask(mt.gt(0)).sqrt()), -1, 1.5),
        ]
        img = ee.Image.cat([x.rename(k) for x, k in zip(idx, KEYS)]).updateMask(clear)
        cover = ee.Image(1).updateMask(im.select("B8").mask()).unmask(0).rename("cover")
        clr = clear.unmask(0).rename("clear")
        st = img.addBands(cover).addBands(clr).reduceRegion(ee.Reducer.mean(), g, scale, maxPixels=1e9, tileScale=4)
        return ee.Feature(None, st).set({"date": im.date().format("YYYY-MM-dd"), "tile": im.get("MGRS_TILE")})

    out = col.map(one).getInfo()["features"]
    return [f["properties"] for f in out]


def merge_days(rows):
    """one view per day: the clearest tile when one tile covers the place, else the tiles weighted by their clear share"""
    by = {}
    for r in rows:
        if r.get("clear") is None:
            continue
        by.setdefault(r["date"], []).append(r)
    out = []
    for d, rs in sorted(by.items()):
        full = [r for r in rs if (r.get("cover") or 0) >= 0.98]
        if full or len(rs) == 1:
            r = max(full or rs, key=lambda r: r["clear"])
            row = {"date": d, "clear": r["clear"], **{k: r.get(k) for k in KEYS}}
        else:
            w = [r["clear"] for r in rs]
            tot = sum(w)
            row = {"date": d, "clear": min(1.0, tot)}
            for k in KEYS:
                vs = [(r.get(k), wi) for r, wi in zip(rs, w) if r.get(k) is not None and wi > 0]
                row[k] = sum(v * wi for v, wi in vs) / sum(wi for _, wi in vs) if vs else None
        if row["clear"] >= CLEAR_MIN and row.get("ndvi") is not None:
            out.append(row)
    return out


def update_place(ee, pl, cache_dir, today, deadline):
    cf = cache_dir / f"{pl['id']}.json"
    c = json.loads(cf.read_text()) if cf.exists() else {}
    if c.get("hash") != pl["hash"]:
        c = {"hash": pl["hash"], "views": [], "done": None}
    scale = scale_for(pl["area_ha"])
    done = dt.date.fromisoformat(c["done"]) if c.get("done") else None
    start = FIRST if done is None else min(done, today) - dt.timedelta(days=LOOKBACK)
    t0 = time.time()
    y = start
    while y <= today:
        if time.time() > deadline:
            log(f"{pl['name']}: time limit; views to {c.get('done')} kept, the rest next run")
            return c, False
        end = min(dt.date(y.year + 1, 1, 1), today + dt.timedelta(days=1))
        rows = merge_days(views(ee, pl["geometry"], y.isoformat(), end.isoformat(), scale))
        keep = [v for v in c["views"] if not (y.isoformat() <= v["date"] < end.isoformat())]
        c["views"] = sorted(keep + rows, key=lambda v: v["date"])
        c["done"] = (end - dt.timedelta(days=1)).isoformat()
        cf.write_text(json.dumps(c, separators=(",", ":")))
        y = end
    log(f"{pl['name']} ({pl['shape']}, {pl['area_ha']:,.0f} ha, {scale} m): {len(c['views'])} clear views "
        f"{c['views'][0]['date'] if c['views'] else ''} to {c['views'][-1]['date'] if c['views'] else ''} ({time.time() - t0:.0f} s)")
    return c, True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--max-minutes", type=float, default=25)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--cache", type=Path, default=CACHE)
    ap.add_argument("--farms", type=Path, default=FARMS, help="farm boundary files (default data/farms)")
    ap.add_argument("--only", help="only places whose id contains this")
    ap.add_argument("--today", help="last day (default: today)")
    a = ap.parse_args()
    deadline = time.time() + a.max_minutes * 60
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    a.out.mkdir(parents=True, exist_ok=True)
    a.cache.mkdir(parents=True, exist_ok=True)
    pls = [p for p in places(a.farms) if not a.only or a.only in p["id"]]
    ee = ee_init()
    index = []
    for pl in pls:
        try:
            c, complete = update_place(ee, pl, a.cache, today, deadline)
        except Exception as e:  # noqa: BLE001 -- one place must not stop the others
            log(f"{pl['name']}: failed ({str(e)[:200]})")
            cf = a.cache / f"{pl['id']}.json"
            c = json.loads(cf.read_text()) if cf.exists() else {"views": []}
            complete = False
            if c.get("hash") != pl["hash"]:
                continue
        if not c["views"]:
            continue
        df = pd.DataFrame(c["views"])[["date", "clear", *KEYS]]
        df.to_csv(a.out / f"{pl['id']}.csv", index=False, float_format="%.4f")
        index.append({k: pl[k] for k in ("id", "name", "kind", "lat", "lon", "shape", "area_ha", "bbox", "hash")}
                     | {"file": f"{pl['id']}.csv", "views": len(df), "first": df.date.iloc[0], "last": df.date.iloc[-1],
                        "complete": complete and c["views"][0]["date"] < "2019-03-01"})
    meta = {"made": dt.datetime.now().astimezone().isoformat(timespec="minutes"), "through": today.isoformat(),
            "collection": "COPERNICUS/S2_SR_HARMONIZED", "clouds": f"Cloud Score+ cs_cdf >= {CS_MIN}", "clear_min": CLEAR_MIN,
            "indices": KEYS, "places": index}
    (a.out / "index.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    log(f"{len(index)} places written to {a.out}")


if __name__ == "__main__":
    main()

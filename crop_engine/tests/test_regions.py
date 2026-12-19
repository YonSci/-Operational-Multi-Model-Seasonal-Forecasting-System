"""Forecast regions (scripts/regions.py): Kenya keeps every grid and path the input scripts always used; other
regions get their own grid and files."""
import numpy as np
import pytest

from crop_engine import config as C  # noqa: F401  (puts scripts/ on sys.path)
import regions

B = regions.BASE_DIR


def test_kenya_is_the_platform_grid_and_the_default(monkeypatch):
    monkeypatch.delenv(regions.ENV, raising=False)
    k = regions.get()
    assert k.key == "kenya"
    assert np.array_equal(k.lat, np.arange(-4.875, 5.4, 0.25)) and np.array_equal(k.lon, np.arange(33.625, 41.9, 0.25))
    assert (len(k.lat), len(k.lon)) == (42, 34) and k.bounds == (33.5, -5.0, 42.0, 5.5)


def test_kenya_paths_are_the_old_ones(monkeypatch):
    monkeypatch.setenv(regions.CHIRPS_ENV, "v2")                   # the CHIRPS v2 record: every path as before
    k = regions.get("kenya")
    assert k.obs_run == B / "outputs" / "ecmwf_oct_obs_latest"
    assert k.fao_wb == B / "outputs" / "fao_wb"
    assert k.chirps_v3(2026) == B / "data" / "chirps_v3" / "chirps_v3_p25_kenya_2026.nc"
    assert k.soil == B / "data" / "soilgrids" / "soil_hydraulics_kenya_p25.nc"
    assert k.soil_raw == B / "data" / "soilgrids" / "raw"
    assert k.era5land == B / "data" / "era5land"
    assert k.seas5_rain == B / "data" / "seasonal_pr_downloads_ke" / "ecmwf_oct"
    assert k.chirps_hist == B / "data" / "chirps_pr_ke" / "ke_chirps_pr_r25_1993_2025.nc"
    assert k.chirps_prelim(2026) == B / "data" / "chirps_prelim_2026" / "chirps_prelim_2026_p25_kenya.nc"
    assert k.chirps_final(2026) == B / "data" / "chirps_2026" / "chirps-v2.0.2026.days_p25.nc"
    assert k.pet_clim == B / "data" / "worldclim" / "pet_mhargreaves_clim_kenya.nc"
    assert k.janfeb_cache == B / "outputs" / "ecmwf_oct" / "ECMWF_bc_daily_janfeb.nc"
    assert k.mask is None and regions.cell_mask(k) is None


def test_ethiopia_deyr_grid_covers_its_mask_and_has_its_own_files(monkeypatch):
    monkeypatch.setenv(regions.CHIRPS_ENV, "v2")
    e = regions.get("ethiopia_deyr")
    assert (len(e.lat), len(e.lon)) == (22, 50) and e.bounds == (35.25, 3.5, 47.75, 9.0)
    assert (e.lat * 8 % 2 == 1).all() and (e.lon * 8 % 2 == 1).all()          # x.125 / x.375 / ... (CHIRPS p25)
    assert e.obs_run == B / "outputs" / "ethiopia_deyr" / "ecmwf_oct_obs_latest"
    assert e.chirps_v3(2026).name == "chirps_v3_p25_ethiopia_deyr_2026.nc"
    assert e.seas5_rain == B / "data" / "seasonal_pr_downloads_et" / "ecmwf_oct"
    assert e.chirps_hist == B / "data" / "chirps_pr_et" / "et_chirps_pr_r25_1993_2025.nc"
    assert e.soil_raw.name == "raw_ethiopia_deyr" and e.era5land.name == "era5land_ethiopia_deyr"


def test_ethiopia_mask_keeps_every_cell_overlapping_the_deyr_polygon():
    pytest.importorskip("geopandas")
    e = regions.get("ethiopia_deyr")
    m = regions.cell_mask(e)
    assert m.shape == (22, 50) and 600 < m.sum() < 800
    assert m.any(axis=1).all() and m.any(axis=0).all()                  # the grid is no larger than the mask


def test_region_from_the_environment_and_unknown_names(monkeypatch):
    monkeypatch.setenv(regions.ENV, "ethiopia_deyr")
    assert regions.get().key == "ethiopia_deyr"
    assert regions.get("kenya").key == "kenya"                         # an explicit name wins
    with pytest.raises(ValueError):
        regions.get("atlantis")


def test_scripts_switch_their_paths_with_the_region(monkeypatch):
    monkeypatch.delenv(regions.ENV, raising=False)
    import fao_era5land_gee as g
    import fao_water_balance as fw
    import onset_rules as orl
    try:
        fw.use_region("ethiopia_deyr")
        assert fw.ET0_DIR == B / "outputs" / "ethiopia_deyr" / "fao_wb" / "et0" and fw.SOIL.name == "soil_hydraulics_ethiopia_deyr_p25.nc"
        orl.use_region("ethiopia_deyr")
        assert orl.RAW_OCT == B / "data" / "seasonal_pr_downloads_et" / "ecmwf_oct"
        assert orl.EXT_CACHE == B / "outputs" / "ethiopia_deyr" / "ecmwf_oct" / "ECMWF_bc_daily_janfeb.nc"
        assert g.set_grid("ethiopia_deyr")["dimensions"] == {"width": 250, "height": 110}
    finally:
        fw.use_region("kenya")
        orl.use_region("kenya")
    assert fw.ET0_DIR == B / "outputs" / "fao_wb" / "et0" and orl.PRELIM_2026.name == "chirps_prelim_2026_p25_kenya.nc"
    assert g.set_grid("kenya") == {"dimensions": {"width": 170, "height": 210}, "crsCode": "EPSG:4326",
                                   "affineTransform": {"scaleX": 0.05, "shearX": 0, "translateX": 33.5, "shearY": 0,
                                                       "scaleY": -0.05, "translateY": 5.5}}


def test_chirps_v3_is_the_default_record(monkeypatch):
    monkeypatch.delenv(regions.CHIRPS_ENV, raising=False)
    k = regions.get("kenya")
    d = B / "data" / "chirps_v3_daily"
    assert regions.chirps_version() == "v3" and k.chirps_label == "CHIRPS v3"
    assert k.chirps_hist == d / "chirps_v3_p25_kenya_1993_2025.nc"
    assert k.chirps_obs(2026) == [d / "chirps_v3_p25_kenya_2026.nc"]
    assert k.chirps_v3(2026) == k.chirps_daily(2026) == d / "chirps_v3_p25_kenya_2026.nc"     # the FAO water balance too
    e = regions.get("ethiopia_deyr")
    assert e.chirps_hist == d / "chirps_v3_p25_ethiopia_deyr_1993_2025.nc"


def test_chirps_v2_keeps_final_and_preliminary_and_bad_values_are_refused(monkeypatch):
    monkeypatch.setenv(regions.CHIRPS_ENV, "V2")
    k = regions.get("kenya")
    assert regions.chirps_version() == "v2" and k.chirps_label == "CHIRPS v2"
    assert k.chirps_obs(2026) == [k.chirps_final(2026), k.chirps_prelim(2026)]
    monkeypatch.setenv(regions.CHIRPS_ENV, "v4")
    with pytest.raises(ValueError):
        regions.chirps_version()


def test_the_v3_downloader_takes_sat_from_1998_and_every_month(monkeypatch):
    pytest.importorskip("rasterio")                                # (not installed on CI)
    import fao_download_chirps_v3 as dl
    monkeypatch.delenv(regions.CHIRPS_ENV, raising=False)
    assert (dl.product(1997), dl.product(1998), dl.product(2026)) == ("rnl", "sat", "sat")
    assert dl.months() == tuple(range(1, 13))
    assert dl.final_url(__import__("datetime").date(2026, 10, 3)).endswith("/final/sat/2026/chirps-v3.0.sat.2026.10.03.tif")
    monkeypatch.setenv(regions.CHIRPS_ENV, "v2")                   # the FAO module's own files, as before
    assert dl.product(2026) == "rnl" and dl.months() == (1, 2, 3, 8, 9, 10, 11, 12)
    assert dl.final_url(__import__("datetime").date(2026, 10, 3)).endswith("/final/rnl/p25/2026/chirps-v3.0.rnl.2026.10.03.tif")


def test_a_coastal_cell_keeps_its_land_pixels():
    pytest.importorskip("rasterio")                                # (not installed on CI)
    import fao_download_chirps_v3 as dl
    a = np.full((len(dl.LAT) * 5, len(dl.LON) * 5), 2.0, np.float32)
    a[0, 0] = np.nan                                                # one sea pixel in the north-west cell
    a[-5:, -5:] = np.nan                                            # an all-sea cell (south-east)
    m = dl.block_mean(a)
    assert m.shape == (len(dl.LAT), len(dl.LON)) and m[-1, 0] == 2.0 and np.isnan(m[0, -1])


def test_a_preliminary_day_not_read_again_is_kept_from_the_year_file(monkeypatch, tmp_path):
    # 8 Dec 2026: the 12 Nov preliminary file failed to read once, and the rebuilt year file ended on 11 Nov,
    # dropping 12-30 Nov that the file already had. A day not read again is now kept from the file on disk.
    pytest.importorskip("rasterio")                                # (not installed on CI)
    import datetime as dt
    import pandas as pd
    import xarray as xr
    import fao_download_chirps_v3 as dl
    monkeypatch.delenv(regions.CHIRPS_ENV, raising=False)
    dest = tmp_path / "chirps_v3_p25_kenya_2026.nc"
    monkeypatch.setattr(type(dl.REGION), "chirps_v3", lambda self, year: dest)
    shape = (len(dl.LAT), len(dl.LON))
    days = [dt.date(2026, 11, d) for d in range(1, 6)]               # final to 1 Nov, preliminary 2-5 Nov
    old = days[:4]                                                   # the file on disk: 1-4 Nov
    xr.Dataset({"precip": (("time", "lat", "lon"), np.stack([np.full(shape, 7.0, np.float32)] * len(old))),
                "source": ("time", ["old"] * len(old))},
               coords={"time": pd.to_datetime(old), "lat": dl.LAT, "lon": dl.LON}).to_netcdf(dest)
    monkeypatch.setattr(dl, "SOURCE", "gee", raising=False)
    monkeypatch.setattr(dl, "days_of", lambda year, last: days)
    monkeypatch.setattr(dl, "gee_final", lambda year, want: {days[0]: np.full(shape, 1.0, np.float32)})
    monkeypatch.setattr(dl, "listing", lambda url: [f"chirps-v3.0.prelim.{d:%Y.%m.%d}.tif" for d in days])
    unread = {dt.date(2026, 11, 3), dt.date(2026, 11, 5)}           # 3 Nov is in the file, 5 Nov is not
    monkeypatch.setattr(dl, "read_prelim", lambda d: None if d in unread else np.full(shape, 2.0, np.float32))
    dl.build_year(2026, 2)
    with xr.open_dataset(dest) as ds:
        got = [pd.Timestamp(t).date() for t in ds["time"].values]
        assert got == days[:4]                                       # 3 Nov kept; stops before 5 Nov (in neither)
        assert [float(ds["precip"].values[i].mean()) for i in range(4)] == [1.0, 2.0, 7.0, 2.0]
        assert str(ds["source"].values[2]) == "old"


def test_gaps_inside_the_final_record_are_filled(monkeypatch, tmp_path):
    # 18 Dec 2026: Earth Engine had November but not 8 of its days. Only the days after the final record were filled,
    # so the year file lost those 8 and the seasonal step stopped ("Observed CHIRPS prefix ... has gaps over land").
    pytest.importorskip("rasterio")                                # (not installed on CI)
    import datetime as dt
    import pandas as pd
    import xarray as xr
    import fao_download_chirps_v3 as dl
    monkeypatch.delenv(regions.CHIRPS_ENV, raising=False)
    dest = tmp_path / "chirps_v3_p25_kenya_2026.nc"
    monkeypatch.setattr(type(dl.REGION), "chirps_v3", lambda self, year: dest)
    shape = (len(dl.LAT), len(dl.LON))
    days = [dt.date(2026, 11, d) for d in range(1, 7)]              # final 1, 4, 5 Nov; 2-3 Nov missing; prelim 6 Nov
    xr.Dataset({"precip": (("time", "lat", "lon"), np.stack([np.full(shape, 7.0, np.float32)] * 5)),
                "source": ("time", ["old"] * 5)},
               coords={"time": pd.to_datetime(days[:5]), "lat": dl.LAT, "lon": dl.LON}).to_netcdf(dest)
    monkeypatch.setattr(dl, "SOURCE", "gee", raising=False)
    monkeypatch.setattr(dl, "days_of", lambda year, last: days)
    monkeypatch.setattr(dl, "gee_final", lambda year, want: {d: np.full(shape, 1.0, np.float32)
                                                             for d in (days[0], days[3], days[4])})
    monkeypatch.setattr(dl, "listing", lambda url: [f"chirps-v3.0.prelim.{d:%Y.%m.%d}.tif" for d in days])
    unread = {dt.date(2026, 11, 3)}                                 # 2 Nov read again; 3 Nov kept from the file
    monkeypatch.setattr(dl, "read_prelim", lambda d: None if d in unread else np.full(shape, 2.0, np.float32))
    dl.build_year(2026, 2)
    with xr.open_dataset(dest) as ds:
        got = [pd.Timestamp(t).date() for t in ds["time"].values]
        assert got == days                                          # no gap left
        assert [float(ds["precip"].values[i].mean()) for i in range(6)] == [1.0, 2.0, 7.0, 1.0, 1.0, 2.0]
        assert str(ds["source"].values[2]) == "old"


def test_both_http_reads_of_the_v3_downloader_have_time_limits(monkeypatch):
    pytest.importorskip("rasterio")                                # (not installed on CI)
    import fao_download_chirps_v3 as dl
    seen = []

    class Stop(BaseException):                                      # (read_final catches every Exception)
        pass

    def env(**kw):                                                  # records each read's GDAL options, then stops it
        seen.append(kw)
        raise Stop
    monkeypatch.setattr(dl.rasterio, "Env", env)
    monkeypatch.setattr(dl, "get", lambda url, tries=8: pytest.fail(f"network read: {url}"))
    day = __import__("datetime").date(2026, 11, 4)
    for read in (dl.read_final, dl.read_prelim):
        with pytest.raises(Stop):
            read(day)
    assert len(seen) == 2
    for kw in seen:
        assert {k: kw.get(k) for k in dl.HTTP_LIMITS} == dl.HTTP_LIMITS


def test_gdal_gives_up_on_a_server_that_never_answers():
    """A local server that takes the connection and sends nothing: GDAL must fail within its limits (the option names
    are right), not wait forever as it did on 18 Dec 2026."""
    rasterio = pytest.importorskip("rasterio")                     # (not installed on CI)
    import socket
    import threading
    import time
    import fao_download_chirps_v3 as dl
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    held, stop = [], threading.Event()

    def accept():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                held.append(srv.accept()[0])                        # keep it open, answer nothing
            except OSError:
                pass
    threading.Thread(target=accept, daemon=True).start()
    limits = {**dl.HTTP_LIMITS, "GDAL_HTTP_TIMEOUT": "3", "GDAL_HTTP_LOW_SPEED_TIME": "2", "GDAL_HTTP_MAX_RETRY": "0"}
    t0 = time.time()
    try:
        with rasterio.Env(**limits), pytest.raises(rasterio.errors.RasterioIOError):
            rasterio.open(f"/vsicurl/http://127.0.0.1:{srv.getsockname()[1]}/silent.tif")
    finally:
        stop.set()
        for c in held:
            c.close()
        srv.close()
    assert time.time() - t0 < 30


def test_a_server_that_drips_bytes_is_given_up_on(monkeypatch):
    """urlopen's timeout counts each read; fetch() also stops a whole request that takes too long."""
    pytest.importorskip("rasterio")                                # (not installed on CI)
    import http.server
    import threading
    import time
    import fao_download_chirps_v3 as dl

    class Drip(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "100000")
            self.end_headers()
            try:
                for _ in range(100):                                # 1 kB every 0.1 s: never idle, never done in 1 s
                    self.wfile.write(b"x" * 1000)
                    self.wfile.flush()
                    time.sleep(0.1)
            except OSError:
                pass

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Drip)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/drip.tif"
    try:
        t0 = time.time()
        with pytest.raises(TimeoutError):
            dl.fetch(url, limit=1)
        assert time.time() - t0 < 5
        assert len(dl.fetch(url, limit=60)) == 100000               # a slow file within its limit is read whole
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_gap_earth_engine_lacks_is_read_from_the_chc_final_file_first(monkeypatch, tmp_path):
    # 18 Dec 2026: Earth Engine lacked 8 November days; CHC had them as final files, but only the preliminary files were
    # tried and 2026-11-05's failed 5 times, so the seasonal step stopped on the gap again.
    pytest.importorskip("rasterio")                                # (not installed on CI)
    import datetime as dt
    import pandas as pd
    import xarray as xr
    import fao_download_chirps_v3 as dl
    monkeypatch.delenv(regions.CHIRPS_ENV, raising=False)
    dest = tmp_path / "chirps_v3_p25_kenya_2026.nc"
    monkeypatch.setattr(type(dl.REGION), "chirps_v3", lambda self, year: dest)
    shape = (len(dl.LAT), len(dl.LON))
    days = [dt.date(2026, 11, d) for d in range(1, 6)]              # Earth Engine: 1 and 5 Nov; 2, 3, 4 Nov missing
    monkeypatch.setattr(dl, "SOURCE", "gee", raising=False)
    monkeypatch.setattr(dl, "days_of", lambda year, last: days)
    monkeypatch.setattr(dl, "gee_final", lambda year, want: {d: np.full(shape, 1.0, np.float32) for d in (days[0], days[4])})
    on_chc = {days[1], days[2]}                                     # CHC: final files for 2 and 3 Nov
    monkeypatch.setattr(dl, "listing", lambda url: [dl.final_url(d).rsplit("/", 1)[1] for d in on_chc] if "/final/" in url
                        else [f"chirps-v3.0.prelim.{d:%Y.%m.%d}.tif" for d in days])
    final_read = {days[1]}                                          # 2 Nov read; 3 Nov's read fails -> preliminary
    asked = []

    def final(d, whole=True):
        asked.append((d, whole))
        return np.full(shape, 3.0, np.float32) if d in final_read else None
    monkeypatch.setattr(dl, "read_final", final)
    prelim_asked = []
    monkeypatch.setattr(dl, "read_prelim", lambda d: prelim_asked.append(d) or np.full(shape, 2.0, np.float32))
    dl.build_year(2026, 2)
    assert sorted(asked) == [(days[1], False), (days[2], False)]    # window only: no whole-file download in a gap fill
    assert sorted(prelim_asked) == [days[2], days[3]]               # not 2 Nov, which came from its final file
    with xr.open_dataset(dest) as ds:
        assert [pd.Timestamp(t).date() for t in ds["time"].values] == days
        assert [float(ds["precip"].values[i].mean()) for i in range(5)] == [1.0, 3.0, 2.0, 2.0, 1.0]
        assert str(ds["source"].values[1]).startswith("final sat (CHC")

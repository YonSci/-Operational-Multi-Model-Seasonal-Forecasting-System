"""scripts/update_forecast.py: when the network is down, the steps that failed run again once it is back (4 Dec 2026)."""
import importlib.util
import socket
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("update_forecast", ROOT / "scripts" / "update_forecast.py")
uf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uf)


@pytest.fixture
def no_sleep(monkeypatch):
    slept = []
    monkeypatch.setattr(uf.time, "sleep", lambda s: slept.append(s))
    return slept


def _resolver(monkeypatch, down):
    def fake(host, port, *a, **k):
        if host in down:
            raise socket.gaierror(11001, "getaddrinfo failed")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
    monkeypatch.setattr(uf.socket, "getaddrinfo", fake)


def test_net_down_needs_most_hosts_to_fail(monkeypatch):
    _resolver(monkeypatch, set())
    assert not uf.net_down()
    _resolver(monkeypatch, {"data.ecmwf.int"})                       # one source's own outage
    assert not uf.net_down()
    _resolver(monkeypatch, set(uf.NET_HOSTS[:2]))
    assert not uf.net_down()
    _resolver(monkeypatch, set(uf.NET_HOSTS[:3]))
    assert uf.net_down()
    _resolver(monkeypatch, set(uf.NET_HOSTS))
    assert uf.net_down()


def test_wait_network_returns_when_it_is_back(monkeypatch, no_sleep):
    states = iter([True, True, True, False])
    monkeypatch.setattr(uf, "net_down", lambda hosts=None: next(states))
    assert uf.wait_network(10, "test", poll=1)
    assert len(no_sleep) == 3


def test_wait_network_gives_up(monkeypatch, no_sleep):
    monkeypatch.setattr(uf, "net_down", lambda hosts=None: True)
    clock = iter(range(0, 10_000, 30))                                # 30 s a call
    monkeypatch.setattr(uf.time, "time", lambda: next(clock))
    assert not uf.wait_network(2, "test", poll=60)


def test_wait_network_does_not_wait_when_up(monkeypatch, no_sleep):
    monkeypatch.setattr(uf, "net_down", lambda hosts=None: False)
    assert uf.wait_network(10, "test")
    assert no_sleep == []


def _runs(monkeypatch, codes):
    calls = []

    def fake(cmd, *a, **k):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, codes[min(len(calls), len(codes)) - 1])
    monkeypatch.setattr(uf.subprocess, "run", fake)
    return calls


def test_publish_tries_again_until_it_works(monkeypatch, no_sleep):
    calls = _runs(monkeypatch, [1, 1, 0])
    monkeypatch.setattr(uf, "net_down", lambda hosts=None: False)
    assert uf.publish("note", {}, 60)
    assert len(calls) == 3 and all("publish_daily.py" in str(c[1]) and c[-1] == "note" for c in calls)


def test_publish_waits_for_the_network(monkeypatch, no_sleep):
    calls = _runs(monkeypatch, [1, 0])
    monkeypatch.setattr(uf, "net_down", lambda hosts=None: True)
    waited = []
    monkeypatch.setattr(uf, "wait_network", lambda minutes, why, **k: waited.append(minutes) or True)
    assert uf.publish("note", {}, 60)
    assert len(calls) == 2 and len(waited) == 1 and no_sleep == []


def test_publish_gives_up_after_its_time(monkeypatch, no_sleep):
    calls = _runs(monkeypatch, [1])
    monkeypatch.setattr(uf, "net_down", lambda hosts=None: False)
    assert not uf.publish("note", {}, 0)
    assert len(calls) == 1


def test_fetch_live_reports_a_network_outage(monkeypatch):
    _runs(monkeypatch, [1])
    monkeypatch.setattr(uf, "update_forecast_runs", lambda env: None)
    monkeypatch.setattr(uf, "run_limited", lambda *a, **k: 1)
    monkeypatch.setattr(uf, "net_down", lambda hosts=None: False)
    assert not uf.fetch_live({}, True, ["arc2"], True, "2026-11-30")
    states = iter([False, True, False, False, False, False])          # down after the forecast runs only
    monkeypatch.setattr(uf, "net_down", lambda hosts=None: next(states))
    assert uf.fetch_live({}, True, ["arc2"], True, "2026-11-30")


# -- the dynamical.org downloads (ECMWF extended range, GEFS 35-day) have a time limit (21 Dec 2026) ----------------
def test_a_download_that_hangs_is_stopped_and_the_runs_on_disk_used(monkeypatch, capsys):
    monkeypatch.setattr(uf, "run_limited", lambda cmd, minutes, env, **k: None)
    assert uf.fetch_limited("extended range", ["x"], {}) is None
    assert "extended range: download took over 30 min; stopped, using the runs already on disk" in capsys.readouterr().out
    monkeypatch.setattr(uf, "run_limited", lambda cmd, minutes, env, **k: 1)
    assert uf.fetch_limited("GEFS 35-day", ["x"], {}) == 1
    assert "GEFS 35-day: download failed, using the runs already on disk" in capsys.readouterr().out
    monkeypatch.setattr(uf, "run_limited", lambda cmd, minutes, env, **k: 0)
    assert uf.fetch_limited("GEFS 35-day", ["x"], {}) == 0
    assert capsys.readouterr().out == ""


def test_both_dynamical_downloads_run_under_the_time_limit(monkeypatch):
    limited, plain = [], []
    monkeypatch.setattr(uf, "run_limited", lambda cmd, minutes, env, **k: limited.append((Path(cmd[1]).name, minutes)) or 0)
    monkeypatch.setattr(uf.subprocess, "run", lambda cmd, **k: plain.append(Path(cmd[1]).name) or subprocess.CompletedProcess(cmd, 0))
    monkeypatch.setattr(uf, "BASE_DIR", Path("/nonexistent-base"))
    monkeypatch.setattr(uf, "GAP_DAYS", 0)
    uf.update_forecast_runs({})
    assert limited == [("fetch_ecmwf_extended.py", uf.DYNAMICAL_MINUTES), ("fetch_gefs_35day.py", uf.DYNAMICAL_MINUTES)]
    assert plain == ["forecast_runs.py"]


def test_a_child_that_never_answers_is_stopped_at_the_limit(monkeypatch):
    import sys
    import time
    from crop_engine import proc
    monkeypatch.setattr(proc, "POLL", 0.2)
    t0 = time.time()
    rc = uf.fetch_limited("extended range", [sys.executable, "-c", "import time; time.sleep(600)"], None, minutes=0.03)
    assert rc is None and time.time() - t0 < 30


def test_an_interrupted_extended_range_write_leaves_no_run_on_disk(monkeypatch, tmp_path):
    """A run half written when the download is stopped must not count as "on disk" the next day."""
    np = pytest.importorskip("numpy")
    pd = pytest.importorskip("pandas")
    xr = pytest.importorskip("xarray")
    spec2 = importlib.util.spec_from_file_location("fetch_ecmwf_extended", ROOT / "scripts" / "fetch_ecmwf_extended.py")
    fx = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(fx)
    monkeypatch.setattr(fx, "OUT_DIR", tmp_path)
    init = pd.Timestamp("2026-12-19")
    lat, lon = np.arange(7.5, -7.6, -1.5), np.arange(31.5, 43.6, 1.5)
    ds = xr.Dataset({"precipitation_surface": (("init_time", "lead_time", "ensemble_member", "latitude", "longitude"),
                                               np.full((1, 4, 3, len(lat), len(lon)), 1e-4, np.float32))},
                    coords={"init_time": [init], "lead_time": pd.to_timedelta(np.arange(4), "D"),
                            "ensemble_member": np.arange(3), "latitude": lat, "longitude": lon})
    real = xr.Dataset.to_netcdf

    def half(self, path, *a, **k):
        Path(path).write_bytes(b"CDF half")
        raise KeyboardInterrupt("stopped")
    monkeypatch.setattr(xr.Dataset, "to_netcdf", half)
    with pytest.raises(KeyboardInterrupt):
        fx.fetch(ds, init)
    assert not (tmp_path / "ext_tp_20261219_kenya.nc").exists()
    monkeypatch.setattr(xr.Dataset, "to_netcdf", real)
    out = fx.fetch(ds, init)                                   # the next day: fetched again, whole
    with xr.open_dataset(out) as got:
        assert got.precip.shape == (3, 3, len(lat), len(lon)) and float(got.precip.max()) == pytest.approx(8.64)

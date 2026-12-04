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

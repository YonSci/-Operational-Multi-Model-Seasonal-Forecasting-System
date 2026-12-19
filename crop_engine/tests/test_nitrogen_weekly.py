"""crop_engine.run_nitrogen's weekly refresh (--max-age-days) keeps recent nitrogen levels only when they were made with
the run's crop configuration as well as DSSAT's, as dashboard.write_nitrogen asks: on 17 Dec 2026 levels of the old
crop configuration were kept as recent while the tab dropped them. python -m pytest crop_engine/tests"""
import datetime as dt
import json

import pytest

from crop_engine import config as C
from crop_engine import run_nitrogen as rn


class Rebuilt(Exception):
    """Raised where the rebuild would start: the levels on disk were not kept."""


def _files(tmp_path, monkeypatch, old_config):
    monkeypatch.setattr(C, "RESULTS_OUT", tmp_path / "results")
    monkeypatch.setattr(rn, "N_OUT", tmp_path / "nitrogen")
    C.RESULTS_OUT.mkdir()
    rn.N_OUT.mkdir()
    meta = {"config_hash": "crop-new", "created": "2026-12-15T23:36+03:00",
            "third_engine": {"varieties": ["maize_early"], "config_hash": "dssat-1"}}
    (C.RESULTS_OUT / "seasonal_20261001.json").write_text(json.dumps({"meta": meta}))
    made = (dt.datetime.now().astimezone() - dt.timedelta(days=2)).isoformat()
    (rn.N_OUT / "seasonal_20261001.json").write_text(json.dumps({"meta": {
        "config_hash": old_config, "dssat_config_hash": "dssat-1", "created": made, "nitrogen_hash": "older"}}))

    def rebuilt(*a, **k):
        raise Rebuilt

    monkeypatch.setattr(rn.ro, "load_varieties", rebuilt)


def test_recent_levels_of_the_same_configurations_are_kept(tmp_path, monkeypatch):
    _files(tmp_path, monkeypatch, old_config="crop-new")
    assert rn.run("seasonal_20261001", max_age_days=7) is None


def test_recent_levels_of_another_crop_configuration_are_rebuilt(tmp_path, monkeypatch):
    _files(tmp_path, monkeypatch, old_config="crop-old")
    with pytest.raises(Rebuilt):
        rn.run("seasonal_20261001", max_age_days=7)

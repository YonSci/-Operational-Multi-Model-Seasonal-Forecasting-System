"""The tracker's fixed reference files reach outputs/dashboard before anything reads them."""
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("xarray")
ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("export_dashboard_data", ROOT / "scripts" / "export_dashboard_data.py")
ex = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ex)


def test_the_committed_reference_files_exist():
    for name in ex.REFERENCE_FILES:
        assert (ex.REFERENCE / name).stat().st_size > 0, name


def test_missing_reference_files_are_copied_into_the_dashboard_folder(tmp_path):
    src, out = tmp_path / "src", tmp_path / "dashboard"
    src.mkdir()
    (src / "boundaries.json").write_text('{"type": "FeatureCollection"}')
    (src / "stations.csv").write_text("site,short_name,lat,lon\nA farm,A,0,37\n")
    assert sorted(ex.seed_reference(out, src)) == ["boundaries.json", "stations.csv"]
    assert (out / "stations.csv").read_text() == (src / "stations.csv").read_text()
    assert ex.seed_reference(out, src) == []          # already the same: nothing copied


def test_the_committed_copy_wins_over_a_stale_one(tmp_path):
    src, out = tmp_path / "src", tmp_path / "dashboard"
    src.mkdir(); out.mkdir()
    (src / "stations.csv").write_text("site,short_name,lat,lon\nA farm,A,0,37\n")
    (out / "stations.csv").write_text("site,short_name,lat,lon\nA farm,A farm,1,36\n")
    (out / "grid.csv").write_text("x")                 # computed files are left alone
    assert ex.seed_reference(out, src) == ["stations.csv"]
    assert (out / "stations.csv").read_text() == (src / "stations.csv").read_text()
    assert (out / "grid.csv").read_text() == "x"


def test_the_export_reads_short_names_from_the_seeded_file(tmp_path):
    out = tmp_path / "dashboard"
    ex.seed_reference(out)
    import pandas as pd
    st = pd.read_csv(out / "stations.csv")
    assert (st["short_name"] != st["site"]).any()      # short names, not the full site names

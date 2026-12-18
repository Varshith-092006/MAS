"""DEC-060: the app reads the official benchmark rows from the manifest, so its tables match results.csv and the paper."""
import json

import mas.api.routes as routes


def test_official_endpoint_returns_only_official_rows_of_the_series(tmp_path, monkeypatch):
    root = tmp_path
    (root / "eval").mkdir()
    (root / "eval" / "benchmark_manifest.json").write_text(json.dumps({"runs": [
        {"run_id": "a", "system": "mas", "series": "v3", "official": True, "quality": 0.5, "api_key": "x"},
        {"run_id": "b", "system": "mas", "series": "v3", "official": False, "quality": 0.9},
        {"run_id": "c", "system": "icoder", "series": "v2", "official": True, "quality": 0.4},
    ]}), encoding="utf-8")
    fake_file = root / "mas" / "api" / "routes.py"
    monkeypatch.setattr(routes, "__file__", str(fake_file))
    body = routes.official_benchmark_runs()
    assert body["series"] == "v3"
    assert [r["run_id"] for r in body["runs"]] == ["a"]
    assert "api_key" not in body["runs"][0]  # only the listed fields are exposed


def test_official_endpoint_without_manifest_returns_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(routes, "__file__", str(tmp_path / "mas" / "api" / "routes.py"))
    assert routes.official_benchmark_runs()["runs"] == []

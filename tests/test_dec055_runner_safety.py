"""DEC-055: the runner must not lose finished runs when stopped, and must not reuse run IDs."""
import json

import eval.runner as runner_mod
from mas.db.session import init_db


def test_run_id_is_not_reused_when_only_the_manifest_holds_it(tmp_path, monkeypatch):
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps({"runs": [{"run_id": "mas_dec055_task_r1"},
                                             {"run_id": "mas_dec055_task_r1_attempt2"}]}))
    monkeypatch.setattr(runner_mod, "MANIFEST_FILE", str(manifest))
    init_db()
    # Neither ID is in the database (as after the DEC-052 clean-up), but both are history.
    assert runner_mod.resolve_attempt_run_id("", "mas", "dec055_task", 1) == "mas_dec055_task_r1_attempt3"


def test_free_id_is_still_used_first(tmp_path, monkeypatch):
    monkeypatch.setattr(runner_mod, "MANIFEST_FILE", str(tmp_path / "empty.json"))
    init_db()
    assert runner_mod.resolve_attempt_run_id("", "mas", "dec055_fresh", 1) == "mas_dec055_fresh_r1"


def test_finished_task_is_saved_before_the_next_task_starts(tmp_path, monkeypatch):
    manifest = tmp_path / "m.json"
    monkeypatch.setattr(runner_mod, "MANIFEST_FILE", str(manifest))
    monkeypatch.setattr(runner_mod, "generate_stats_markdown_report", lambda *a, **k: "")
    seen_at_start = []

    def workflow(*a, **k):
        saved = json.loads(manifest.read_text())["runs"] if manifest.exists() else []
        seen_at_start.append(sorted(r["task_id"] for r in saved))
        raise RuntimeError("model failed")  # every task ends as a failed record; enough for this test

    monkeypatch.setattr(runner_mod, "MASWorkflow", workflow)
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps([{"task_id": "d55a", "name": "A", "description": "d", "category": "Work"},
                                 {"task_id": "d55b", "name": "B", "description": "d", "category": "Work"}]))
    runner_mod.EvaluationRunner(results_path=str(tmp_path / "r.csv")).run_benchmark(
        task_count=2, model="fake", use_fake=True, systems=["mas"], tasks_file=str(tasks))
    # When task 2 started, task 1 was already on disk; a runner killed during task 2 loses nothing finished.
    assert seen_at_start == [[], ["d55a"]]


def test_each_finished_run_is_saved_before_the_next_system_runs(tmp_path, monkeypatch):
    manifest = tmp_path / "m.json"
    monkeypatch.setattr(runner_mod, "MANIFEST_FILE", str(manifest))
    monkeypatch.setattr(runner_mod, "generate_stats_markdown_report", lambda *a, **k: "")

    def workflow(*a, **k):
        raise RuntimeError("model failed")

    seen = []
    real = runner_mod.EvaluationRunner._run_single_agent

    def spy(self, *a, **k):
        saved = json.loads(manifest.read_text())["runs"] if manifest.exists() else []
        seen.append(sorted(r["system"] for r in saved))
        return real(self, *a, **k)

    monkeypatch.setattr(runner_mod, "MASWorkflow", workflow)
    monkeypatch.setattr(runner_mod.EvaluationRunner, "_run_single_agent", spy)
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps([{"task_id": "d55c", "name": "C", "description": "d", "category": "Work"}]))
    runner_mod.EvaluationRunner(results_path=str(tmp_path / "r.csv")).run_benchmark(
        task_count=1, model="fake", use_fake=True, systems=["mas", "single"], tasks_file=str(tasks))
    # The MAS run of the same task is on disk before the single agent starts.
    assert seen == [["mas"]]


def test_driver_sleep_works_without_timezone_data(monkeypatch):
    """DEC-058: Windows has no tzdata, so ZoneInfo fails; the driver must fall back instead of crashing."""
    import datetime as dt
    import importlib.util
    import pathlib

    path = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "run_december_experiments.py"
    spec = importlib.util.spec_from_file_location("run_december_experiments", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def no_tzdata(name):
        raise ModuleNotFoundError("No module named 'tzdata'")

    monkeypatch.setattr(mod, "ZoneInfo", no_tzdata)
    tz = mod.pacific_tz()
    assert tz.utcoffset(None) == dt.timedelta(hours=-8)
    now = dt.datetime(2026, 12, 15, 2, 4, 40, tzinfo=tz)  # 15:34:40 IST
    secs, nxt = mod.seconds_until_reset(now)
    assert nxt == dt.datetime(2026, 12, 16, 0, 10, tzinfo=tz)
    assert 0 < secs < 24 * 3600

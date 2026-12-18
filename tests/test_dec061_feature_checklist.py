"""DEC-061: feature checklist (Manager -> Developer -> AST coverage check) and Developer format repair.

All offline: a scripted fake LLM, no network calls.
"""

import json
import os

import pytest

import mas.agents.developer as developer_mod
import mas.agents.manager as manager_mod
from mas.agents.developer import DeveloperAgent, salvage_plain_python
from mas.agents.manager import FEATURE_STEP, ManagerAgent
from mas.analysis.deterministic_checker import DeterministicRepairChecker
from mas.analysis.feature_coverage import check_features, check_workspace, features_prompt
from mas.core.llm import ModelResult, extract_json
from mas.core.schemas import MAX_FEATURES, TaskPlan

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ScriptedLLM:
    """Returns the given answers in order and records every prompt."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def generate(self, messages, **kwargs):
        self.calls.append(messages)
        text = self.answers.pop(0) if self.answers else ""
        return ModelResult(
            text=text, model_name="fake", requested_model="fake", provider_model_version="fake",
            input_tokens=10, output_tokens=len(text) // 4, total_tokens=10 + len(text) // 4, latency_ms=1,
            request_id="r", estimated_cost=0.0, parsed_json=extract_json(text) if text else None,
            execution_mode="OFFLINE", token_provenance="TEST",
        )


FEATURES = [
    {"name": "Add an item", "code_name": "add_item"},
    {"name": "Show the summary", "code_name": "show_summary"},
]


# ---------- schema ----------

def test_taskplan_features_are_normalised_deduplicated_and_capped():
    raw = ["Add Item", {"name": "Export data", "code_name": "exportDataToFile"}, {"name": "dup", "code_name": "add item"}, 7]
    raw += [f"feature number {i}" for i in range(12)]
    plan = TaskPlan(id="p", task_id="t", name="n", description="d", features=raw)
    codes = [f.code_name for f in plan.features]
    assert codes[:2] == ["add_item", "export_data_to_file"]
    assert len(codes) == len(set(codes)) == MAX_FEATURES


def test_taskplan_without_features_still_valid():
    assert TaskPlan(id="p", task_id="t", name="n", description="d").features == []


# ---------- coverage check ----------

def test_implemented_feature_counts_and_missing_one_is_reported():
    code = {"main.py": "def add_item(items, x):\n    items.append(x)\n    return items\n"}
    cov = check_features(FEATURES, code)
    assert (cov["total"], cov["implemented"]) == (2, 1)
    assert cov["findings"] == ["Feature not implemented: 'Show the summary' (no function, method or class named `show_summary`)."]


def test_a_name_with_a_stub_body_does_not_count():
    code = {"main.py": 'def add_item():\n    """Adds."""\n    pass\n\ndef show_summary():\n    raise NotImplementedError\n'}
    cov = check_features(FEATURES, code)
    assert cov["implemented"] == 0
    assert all("only a stub" in f for f in cov["findings"])


def test_methods_and_camelcase_classes_count_but_test_files_do_not():
    code = {
        "store.py": "class Store:\n    def add_item(self, x):\n        self.items = [x]\n",
        "report.py": "class ShowSummary:\n    def run(self):\n        return 'ok'\n",
        "test_main.py": "def show_summary():\n    return 1\n",
    }
    assert check_features(FEATURES, code)["implemented"] == 2
    only_test = {"test_main.py": "def add_item():\n    return 1\n"}
    assert check_features(FEATURES[:1], only_test)["implemented"] == 0


def test_no_checklist_means_full_coverage_and_no_findings(tmp_path):
    assert check_workspace([], str(tmp_path)) == {"total": 0, "implemented": 0, "missing": [], "coverage": 1.0, "findings": []}
    assert features_prompt([]) == ""


def test_deterministic_checker_reports_missing_features_only_when_given(tmp_path):
    (tmp_path / "main.py").write_text("def add_item():\n    return 1\n\nif __name__ == '__main__':\n    add_item()\n")
    assert DeterministicRepairChecker.run_checks(str(tmp_path), run_smoke=False) == []
    errs = DeterministicRepairChecker.run_checks(str(tmp_path), run_smoke=False, features=FEATURES)
    assert errs == ["Feature not implemented: 'Show the summary' (no function, method or class named `show_summary`)."]


# ---------- Manager prompt ----------

V3_MANAGER_STEP_5 = (
    "5. Return a valid TaskPlan JSON with keys: id, task_id, name, description, complexity, files, sprint_goals, "
    "acceptance_criteria, ambiguities. Keep descriptions and acceptance criteria clear, direct, and concise to ensure "
    "the complete JSON object finishes without truncation."
)

PLAN_JSON = json.dumps({
    "id": "p1", "task_id": "t", "name": "n", "description": "d", "complexity": "SIMPLE",
    "files": ["main.py"], "sprint_goals": [], "acceptance_criteria": ["runs"], "ambiguities": [],
    "features": FEATURES,
})


def _run_manager(monkeypatch, enabled):
    monkeypatch.setattr(manager_mod, "feature_checklist_enabled", lambda: enabled)
    llm = ScriptedLLM([PLAN_JSON])
    state = {"run_id": "unknown", "requirement": "Write a small program.", "artifacts": {}}
    state = ManagerAgent(llm=llm).run(state)
    return llm.calls[0][0]["content"], state["artifacts"]["TaskPlan"]


def test_manager_asks_for_features_in_the_same_single_call(monkeypatch):
    prompt, plan = _run_manager(monkeypatch, True)
    assert FEATURE_STEP in prompt and "acceptance_criteria, features, ambiguities" in prompt
    assert [f["code_name"] for f in plan["features"]] == ["add_item", "show_summary"]


def test_manager_prompt_with_checklist_off_is_exactly_v3(monkeypatch):
    prompt, plan = _run_manager(monkeypatch, False)
    assert FEATURE_STEP not in prompt
    assert prompt.endswith(V3_MANAGER_STEP_5)
    assert plan["features"] == []


def test_prompts_contain_no_task_specific_words():
    with open(os.path.join(ROOT, "eval", "tasks_v2.json"), encoding="utf-8") as fh:
        tasks = json.load(fh)
    tasks = tasks.get("tasks", tasks) if isinstance(tasks, dict) else tasks
    names = {str(t.get("name") or t.get("task_name") or "").lower() for t in tasks} - {""}
    text = (FEATURE_STEP + features_prompt(FEATURES)).lower()
    assert names and not [n for n in names if n in text]


# ---------- Developer: checklist in the prompt, format repair ----------

GOOD = "=== FILE: main.py ===\ndef add_item():\n    return 1\n\nprint(add_item())\n=== END FILE ===\n"


def _dev_state(tmp_path, features=None):
    return {
        "run_id": "unknown", "requirement": "Write a small program.", "workspace_path": str(tmp_path),
        "iteration": 1, "artifacts": {"TaskPlan": {"acceptance_criteria": ["runs"], "features": features or []}},
    }


def test_developer_prompt_lists_the_checklist(tmp_path):
    llm = ScriptedLLM([GOOD])
    DeveloperAgent(llm=llm).run(_dev_state(tmp_path, FEATURES))
    prompt = llm.calls[0][1]["content"]
    assert "Feature Checklist" in prompt and "implement as `show_summary`" in prompt


def test_empty_answer_is_requested_once_more(tmp_path, monkeypatch):
    monkeypatch.setattr(developer_mod, "format_repair_enabled", lambda: True)
    llm = ScriptedLLM(["", GOOD])
    state = DeveloperAgent(llm=llm).run(_dev_state(tmp_path))
    assert len(llm.calls) == 2 and state["changed_files"] == ["main.py"]


def test_without_format_repair_an_empty_answer_uses_a_validation_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(developer_mod, "format_repair_enabled", lambda: False)
    llm = ScriptedLLM(["", GOOD])
    DeveloperAgent(llm=llm).run(_dev_state(tmp_path))
    second_prompt = llm.calls[1][1]["content"]
    assert "Validator Feedback" in second_prompt  # the old behaviour: the retry carries an error message


def test_plain_python_answer_is_saved_as_main_py_without_another_call(tmp_path, monkeypatch):
    monkeypatch.setattr(developer_mod, "format_repair_enabled", lambda: True)
    plain = "Here is the program.\nimport sys\n\ndef main():\n    print('hi')\n\nif __name__ == '__main__':\n    main()\n"
    llm = ScriptedLLM([plain])
    DeveloperAgent(llm=llm).run(_dev_state(tmp_path))
    assert len(llm.calls) == 1
    assert (tmp_path / "main.py").read_text(encoding="utf-8").startswith("import sys")


@pytest.mark.parametrize("text", ["", "I cannot do that.", "x = 1\n", "import os\ndef f(:\n", "```python\ndef f():\n  pass\n```"])
def test_salvage_rejects_prose_fragments_broken_code_and_fenced_text(text):
    assert salvage_plain_python(text) is None

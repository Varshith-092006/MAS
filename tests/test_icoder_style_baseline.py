"""DEC-056: iCoder-style baseline (our reimplementation from the iCoder paper). Offline only."""
import json
from types import SimpleNamespace

import eval.runner as runner_mod
from mas.baselines import icoder_style as ic

GOOD_MAIN = (
    "import sys\n\n"
    "class Counter:\n"
    "    def __init__(self):\n"
    "        self.n = 0\n\n"
    "    def add(self, k):\n"
    "        self.n += k\n"
    "        return self.n\n\n"
    "def main():\n"
    "    c = Counter()\n"
    "    print(c.add(1))\n\n"
    "if __name__ == '__main__':\n"
    "    main()\n"
)
BAD_MAIN = "def main():\n    raise RuntimeError('boom')\n\nif __name__ == '__main__':\n    main()\n"
UML = "@startuml\nclass Counter {\n  -n: int\n  +add(k): int\n}\n@enduml"
PLAN_2_SPRINTS = {
    "complexity": "LOW",
    "subsystems": [{"name": "core", "stories": [
        {"id": "US1", "story": "As a user, I want to add, so that I count", "acceptance": ["prints a number"], "priority": 1},
        {"id": "US2", "story": "As a user, I want to see help, so that I learn", "acceptance": [], "priority": 2}]}],
    "sprints": [["US1"], ["US2"]],
}


def files(main_src):
    return f"=== FILE: main.py ===\n{main_src}=== END FILE ===\n"


class Scripted:
    """Answers per agent from a queue; records every call (agent, user prompt)."""

    def __init__(self, answers):
        self.answers = {k: list(v) for k, v in answers.items()}
        self.calls = []
        self.default_model = "scripted"

    def generate(self, messages, model=None, run_id=None, agent_name="", max_tokens=0, **kw):
        self.calls.append((agent_name, messages[-1]["content"]))
        queue = self.answers[agent_name]
        text = queue.pop(0) if len(queue) > 1 else queue[0]
        return SimpleNamespace(text=text, parsed_json=None)


def review(decision, *comments):
    return json.dumps({"decision": decision, "comments": list(comments)})


def test_review_comes_before_test_and_revise_triggers_devbot(tmp_path):
    llm = Scripted({
        "icoder_rabot": [json.dumps(PLAN_2_SPRINTS)],
        "icoder_umlbot": [UML],
        "icoder_devbot": [files(GOOD_MAIN)],
        "icoder_reviewbot": [review("REVISE", "main.py: add a docstring"), review("PASS"), review("PASS")],
    })
    b = ic.ICoderStyleBaseline(llm)
    out = b.run("Build a counter.", run_id="ic_t1", model="scripted", workspace_base=str(tmp_path))
    agents = [a for a, _ in llm.calls]
    # Sprint 1: UML, Dev, Review(REVISE), Dev fix, Review(PASS) -> test passes. Sprint 2: UML, Dev, Review(PASS).
    assert agents == ["icoder_rabot",
                      "icoder_umlbot", "icoder_devbot", "icoder_reviewbot", "icoder_devbot", "icoder_reviewbot",
                      "icoder_umlbot", "icoder_devbot", "icoder_reviewbot"]
    assert out["sprints"] == 2 and out["sprint_results"] == ["PASSED", "PASSED"]
    assert [(s["D"], s["T"]) for s in out["trace"]] == [(1, None), (0, 1), (0, 1)]
    assert out["files"] == ["main.py"]


def test_failed_test_goes_back_to_review_with_the_test_result(tmp_path):
    llm = Scripted({
        "icoder_rabot": [json.dumps({**PLAN_2_SPRINTS, "sprints": [["US1", "US2"]]})],
        "icoder_umlbot": [UML],
        "icoder_devbot": [files(BAD_MAIN), files(GOOD_MAIN)],
        "icoder_reviewbot": [review("PASS"), review("PASS"), review("PASS")],
    })
    out = ic.ICoderStyleBaseline(llm).run("Build a counter.", run_id="ic_t2", model="scripted", workspace_base=str(tmp_path))
    reviews = [u for a, u in llm.calls if a == "icoder_reviewbot"]
    assert "Test result (the program failed)" not in reviews[0]
    assert "Test result (the program failed)" in reviews[1] and "boom" in reviews[1]
    # Even though ReviewBot said PASS, a failed test forces a revision (eq. 5), then the fixed code passes.
    assert [(s["D"], s["T"]) for s in out["trace"]] == [(0, 0), (1, None), (0, 1)]
    assert out["sprint_results"] == ["PASSED"]


def test_iterations_are_bounded_by_k(tmp_path):
    llm = Scripted({
        "icoder_rabot": [json.dumps({**PLAN_2_SPRINTS, "sprints": [["US1", "US2"]]})],
        "icoder_umlbot": [UML],
        "icoder_devbot": [files(GOOD_MAIN)],
        "icoder_reviewbot": [review("REVISE", "never happy")],
    })
    out = ic.ICoderStyleBaseline(llm, k_max=3).run("x", run_id="ic_t3", model="scripted", workspace_base=str(tmp_path))
    agents = [a for a, _ in llm.calls]
    assert agents.count("icoder_reviewbot") == 3
    assert agents.count("icoder_devbot") == 1 + 2  # first draft + fixes after reviews 1 and 2 only
    assert out["sprint_results"] == ["MAX_ITERATIONS"]


def test_invalid_plan_falls_back_to_one_sprint_without_retry(tmp_path):
    llm = Scripted({
        "icoder_rabot": ["not json at all"],
        "icoder_umlbot": [UML],
        "icoder_devbot": [files(GOOD_MAIN)],
        "icoder_reviewbot": [review("PASS")],
    })
    out = ic.ICoderStyleBaseline(llm).run("x", run_id="ic_t4", model="scripted", workspace_base=str(tmp_path))
    assert [a for a, _ in llm.calls].count("icoder_rabot") == 1
    assert out["sprints"] == 1


def test_sprints_are_capped():
    plan = {"subsystems": [{"stories": [{"id": f"US{i}", "story": "s"} for i in range(1, 6)]}],
            "sprints": [["US1"], ["US2"], ["US3"], ["US4"], ["US5"]]}
    llm = Scripted({"icoder_rabot": [json.dumps(plan)]})
    p = ic.ICoderStyleBaseline(llm, max_sprints=3).plan("x", "ic_t5", "scripted")
    assert p["sprints"] == [["US1"], ["US2"], ["US3", "US4", "US5"]]


def test_reverse_analysis_finds_cycles_deviations_and_placeholders():
    src = {
        "a.py": "import b\nclass Counter:\n    def add(self, k):\n        pass\n",
        "b.py": "import a\n# TODO finish\n",
    }
    g = ic.dependency_graph(src)
    assert g["edges"]["a.py"] == ["b.py"] and g["cycles"]
    devs = ic.design_deviations(ic.design_structure(UML + "\n@startuml\nclass Report {\n}\n@enduml"), ic.code_structure(src))
    assert "class Report from the design is missing in the code" in devs
    holes = ic.placeholders(src)
    assert any("add has no implementation" in h for h in holes) and any("TODO" in h for h in holes)


def test_prompts_have_no_task_specific_words():
    tasks = json.load(open("eval/tasks_v2.json", encoding="utf-8"))
    prompts = " ".join([ic.RABOT_PROMPT, ic.UMLBOT_PROMPT, ic.DEVBOT_PROMPT, ic.REVIEWBOT_PROMPT]).lower()
    for t in tasks:
        assert t["name"].lower() not in prompts


def test_runner_runs_icoder_system_in_simulation(tmp_path, monkeypatch):
    monkeypatch.setattr(runner_mod, "MANIFEST_FILE", str(tmp_path / "m.json"))
    monkeypatch.setattr(runner_mod, "generate_stats_markdown_report", lambda *a, **k: "")
    tasks = tmp_path / "tasks.json"
    tasks.write_text('[{"task_id": "t1", "name": "T", "description": "Count things.", "category": "Work"}]')
    runner_mod.EvaluationRunner(results_path=str(tmp_path / "r.csv")).run_benchmark(
        task_count=1, model="fake", use_fake=True, systems=["icoder"], tasks_file=str(tasks))
    runs = json.loads((tmp_path / "m.json").read_text())["runs"]
    assert [(r["system"], r["status"], r["official"]) for r in runs] == [("icoder", "SIMULATION_ONLY", False)]
    assert runs[0]["run_id"].startswith("sim_icoder_t1_r1")

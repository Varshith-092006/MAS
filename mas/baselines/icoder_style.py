"""iCoder-style baseline (system id: "icoder"): our reimplementation of iCoder from its paper.

iCoder (You et al., Information and Software Technology 198 (2026) 108224) has no public code, so
this module rebuilds it from the paper's description (Sections 3.2-3.3) to allow a same-conditions
comparison. Always call it "iCoder-style baseline (our reimplementation)", never "iCoder".

Workflow, following the paper:
  RABot      requirement -> subsystems -> user stories ("As a [role], I want to [action], so that
             [goal]" + acceptance criteria + priority) -> Sprint backlog. Subsystem count follows the
             paper's complexity rule (Sec. 3.3.3).
  per Sprint:
    UMLBot   forward design: PlantUML use case, class, sequence and activity views, with step-by-step
             reasoning and a one-shot format example (Sec. 3.2.2).
    DevBot   writes the code for the Sprint's stories under the UML constraints, integrating the
             code of earlier Sprints (Sec. 3.2.3).
    loop i = 1..K (Sec. 3.3.4, eq. 1-6):
      reverse dependency graph G_i (imports, calls, cycles) and reverse UML from the code, compared
      with the design UML; placeholder scan (TODO / pass)                       [deterministic, R-DCGG]
      ReviewBot review R_i -> D_i (1 = revise)                                  [LLM]
      D_i = 1           -> DevBot revises with the review comments              [LLM]
      D_i = 0           -> automated executable test T_i                        [deterministic]
      T_i = 0           -> the test result goes back to the review stage (secondary loop)
      stop when D_i = 0 and T_i = 1, or i = K

Choices the paper leaves open (recorded in DECISIONS.md DEC-056):
  - K = 3. The paper does not give K; it reports that most Sprints finish in 1 to 3 iterations.
  - At most 3 Sprints per task, to fit the free-tier request budget (simple SRDD tasks rarely need more).
  - The executable test is the headless smoke run of the entry point (the paper does not specify it).

Fairness (AGENTS.md rule 5): the same requirement text, provider, model, temperature, output cap,
token logger, per-run token cap and frozen evaluator as MAS, ChatDev and the single agent. DevBot uses
the same generic generation rules as MAS and the single agent. Prompts contain no task-specific words.
"""

import ast
import json
import os
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from mas.agents.developer import GENERATION_RULES, max_output_tokens, parse_delimiter_blocks
from mas.core.llm import FakeLLMProvider, LLMProvider, TokenCapExceededError, token_logger

SYSTEM_ID = "icoder"
K_MAX_ITERATIONS = 3
MAX_SPRINTS = 3
MAX_CODE_CHARS = 24000

# ---------------------------------------------------------------- prompts (role layer + process layer)
RABOT_PROMPT = (
    "You are RABot, the requirement analysis agent of a software team that works in Scrum Sprints.\n"
    "Responsibility: turn the requirement into subsystems, user stories and a Sprint plan.\n"
    "Steps:\n"
    "1. Judge complexity. LOW: fewer than 3 functional themes -> 1 to 3 subsystems. "
    "MEDIUM: several functional areas or data flows -> 3 to 4 subsystems. "
    "HIGH: many roles, cross-module dependencies or complex data processing -> 5 or more subsystems.\n"
    "2. For each subsystem write user stories: \"As a [role], I want to [action], so that [goal]\", "
    "each with acceptance criteria and a priority (1 = highest).\n"
    f"3. Plan Sprints: high-priority and foundational stories first, at most {MAX_SPRINTS} Sprints.\n"
    "Answer with JSON only, in this shape:\n"
    '{"complexity": "LOW", "subsystems": [{"name": "...", "stories": [{"id": "US1", "story": "As a ..., '
    'I want to ..., so that ...", "acceptance": ["..."], "priority": 1}]}], "sprints": [["US1", "US2"], ["US3"]]}'
)

UMLBOT_PROMPT = (
    "You are UMLBot, the design agent. Responsibility: design the software for the given user stories "
    "as PlantUML, so that a developer can implement it exactly.\n"
    "Think step by step: roles and use cases; then classes with attributes, method signatures and "
    "relations; then the call order of the main scenario; then the control flow.\n"
    "Then output exactly one PlantUML block per view, in this order: use case, class, sequence, activity. "
    "Keep each view short. Follow this format example (the names are placeholders):\n"
    "@startuml\nactor User\nUser --> (Manage records)\n@enduml\n"
    "@startuml\nclass RecordStore {\n  -records: list\n  +add(record): None\n  +find(key): Record\n}\n"
    "class Record {\n  +key: str\n}\nRecordStore o-- Record\n@enduml\n"
    "@startuml\nUser -> RecordStore: add(record)\n@enduml\n"
    "@startuml\nstart\n:read input;\n:add record;\nstop\n@enduml\n"
    "If an existing design is given, keep it and only extend it for the new stories."
)

DEVBOT_PROMPT = (
    "You are DevBot, the code generation agent. Responsibility: implement the Sprint's user stories in "
    "Python, strictly following the UML design (class names, method signatures, dependencies), and "
    "integrate the existing code of earlier Sprints. The entry point must be main.py.\n"
    "Output every new or changed file in full, exactly like this:\n"
    "=== FILE: <filename> ===\n<raw code>\n=== END FILE ===\n"
    "Unchanged files may be left out. Do not use placeholders, pass-only stubs or TODO comments.\n"
    + GENERATION_RULES
)

REVIEWBOT_PROMPT = (
    "You are ReviewBot, the code review agent. Responsibility: decide whether the code needs another "
    "revision. Review three aspects:\n"
    "1. Structural completeness: every referenced class or module is defined and imported, every method "
    "is fully implemented (no TODO or pass), and the code matches the UML design (see the deviations).\n"
    "2. Correctness: defects or logic errors that would make the program fail or behave wrongly, "
    "including any test failure shown.\n"
    "3. Requirement consistency: every user story of the Sprint is implemented.\n"
    "Use the dependency graph to locate problems. Answer with JSON only:\n"
    '{"decision": "PASS" or "REVISE", "comments": ["file: specific problem and how to fix it", ...]}\n'
    "Choose PASS only if there is nothing important to fix."
)


def _safe_rel_path(name: str) -> Optional[str]:
    name = (name or "").strip().replace("\\", "/").lstrip("/")
    if not name or ".." in name.split("/") or ":" in name:
        return None
    return name


def _json_from(res) -> Optional[Dict[str, Any]]:
    if isinstance(getattr(res, "parsed_json", None), dict):
        return res.parsed_json
    text = (getattr(res, "text", "") or "").strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


# ---------------------------------------------------------------- deterministic analysis (R-DCGG, reverse UML)
def read_project(workspace: str) -> Dict[str, str]:
    files = {}
    for root, _, names in os.walk(workspace):
        for n in sorted(names):
            if n.endswith(".py"):
                p = os.path.join(root, n)
                rel = os.path.relpath(p, workspace).replace("\\", "/")
                try:
                    files[rel] = open(p, encoding="utf-8").read()
                except OSError:
                    pass
    return files


def dependency_graph(files: Dict[str, str]) -> Dict[str, Any]:
    """Reverse code dependency graph: files are nodes; import edges between project modules; cycles."""
    modules = {f[:-3].replace("/", "."): f for f in files}
    edges: Dict[str, List[str]] = {f: [] for f in files}
    syntax_errors = []
    for f, src in files.items():
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            syntax_errors.append(f"{f}: syntax error line {e.lineno}: {e.msg}")
            continue
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for n in names:
                if n in modules and modules[n] != f and modules[n] not in edges[f]:
                    edges[f].append(modules[n])
    cycles, seen = [], set()

    def visit(node, path):
        if node in path:
            cyc = path[path.index(node):] + [node]
            key = frozenset(cyc)
            if key not in seen:
                seen.add(key)
                cycles.append(" -> ".join(cyc))
            return
        for nxt in edges.get(node, []):
            visit(nxt, path + [node])

    for f in files:
        visit(f, [])
    return {"edges": edges, "cycles": cycles, "syntax_errors": syntax_errors}


def code_structure(files: Dict[str, str]) -> Dict[str, List[str]]:
    """Reverse UML: classes and their methods found in the code."""
    out: Dict[str, List[str]] = {}
    for src in files.values():
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                out[node.name] = [b.name for b in node.body if isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef))]
    return out


def design_structure(uml: str) -> Dict[str, List[str]]:
    """Classes and methods declared in the PlantUML class view."""
    out: Dict[str, List[str]] = {}
    current = None
    for line in (uml or "").splitlines():
        s = line.strip()
        m = re.match(r"^(?:abstract\s+)?(?:class|interface)\s+(\w+)", s)
        if m:
            current = m.group(1)
            out.setdefault(current, [])
            if not s.endswith("{"):
                current = None
            continue
        if current and s.startswith("}"):
            current = None
            continue
        if current:
            mm = re.match(r"^[+\-#~]?\s*(?:\{\w+\}\s*)?(\w+)\s*\(", s)
            if mm:
                out[current].append(mm.group(1))
    return out


def design_deviations(design: Dict[str, List[str]], code: Dict[str, List[str]]) -> List[str]:
    devs = []
    for cls, methods in design.items():
        if cls not in code:
            devs.append(f"class {cls} from the design is missing in the code")
            continue
        for m in methods:
            if m not in code[cls] and m != cls:
                devs.append(f"method {cls}.{m} from the design is missing in the code")
    return devs


def placeholders(files: Dict[str, str]) -> List[str]:
    found = []
    for f, src in files.items():
        if re.search(r"#\s*TODO|\bTODO\b", src):
            found.append(f"{f}: TODO left in the code")
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                body = [b for b in node.body if not (isinstance(b, ast.Expr) and isinstance(getattr(b, "value", None), ast.Constant)
                                                     and isinstance(b.value.value, str))]
                if not body or all(isinstance(b, ast.Pass) or (isinstance(b, ast.Expr) and isinstance(getattr(b, "value", None), ast.Constant)
                                                               and b.value.value is Ellipsis) for b in body):
                    found.append(f"{f}: function {node.name} has no implementation")
                elif len(body) == 1 and isinstance(body[0], ast.Raise) and "NotImplementedError" in ast.dump(body[0]):
                    found.append(f"{f}: function {node.name} raises NotImplementedError")
    return found


def run_test(workspace: str) -> Tuple[bool, str]:
    """Automated executable test T_i: headless smoke run of the entry point."""
    try:
        from mas.analysis.sandbox import SandboxRunner
        res = SandboxRunner().smoke_run(workspace)
    except Exception as exc:  # sandbox unavailable: report, do not crash the run
        return False, f"test could not run: {exc}"
    ok = res.exit_code == 0 and not getattr(res, "timed_out", False)
    detail = f"exit code {res.exit_code}" + (" (timed out)" if getattr(res, "timed_out", False) else "")
    err = (res.stderr or "")[-1500:]
    return ok, detail + ("\n" + err if err and not ok else "")


# ---------------------------------------------------------------- the baseline
class ICoderStyleBaseline:
    def __init__(self, llm: LLMProvider, k_max: int = K_MAX_ITERATIONS, max_sprints: int = MAX_SPRINTS):
        self.llm = llm
        self.k_max = k_max
        self.max_sprints = max_sprints
        self.trace: List[Dict[str, Any]] = []

    def _call(self, agent: str, system: str, user: str, run_id: str, model: Optional[str]):
        return self.llm.generate(
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            model=model or getattr(self.llm, "default_model", None),
            run_id=run_id, agent_name=agent, max_tokens=max_output_tokens(),
        )

    # RABot
    def plan(self, requirement: str, run_id: str, model: Optional[str]) -> Dict[str, Any]:
        res = self._call("icoder_rabot", RABOT_PROMPT, requirement, run_id, model)
        data = _json_from(res) or {}
        stories = {}
        for sub in data.get("subsystems") or []:
            for st in (sub or {}).get("stories") or []:
                if isinstance(st, dict) and st.get("id"):
                    stories[str(st["id"])] = st
        sprints = [[str(i) for i in sp if str(i) in stories] for sp in (data.get("sprints") or []) if isinstance(sp, list)]
        sprints = [sp for sp in sprints if sp]
        planned = {i for sp in sprints for i in sp}
        leftover = [i for i in stories if i not in planned]
        if leftover:
            sprints.append(leftover)
        if len(sprints) > self.max_sprints:  # merge the tail into the last allowed Sprint
            sprints = sprints[: self.max_sprints - 1] + [[i for sp in sprints[self.max_sprints - 1:] for i in sp]]
        if not stories or not sprints:  # invalid plan: one Sprint covering the whole requirement (no retry)
            stories = {"US1": {"id": "US1", "story": "Implement the whole requirement.", "acceptance": [], "priority": 1}}
            sprints = [["US1"]]
        return {"complexity": data.get("complexity"), "stories": stories, "sprints": sprints}

    @staticmethod
    def _stories_text(stories: Dict[str, Any], ids: List[str]) -> str:
        lines = []
        for i in ids:
            st = stories[i]
            acc = "; ".join(str(a) for a in (st.get("acceptance") or []))
            lines.append(f"- {i}: {st.get('story', '')}" + (f" Acceptance: {acc}" if acc else ""))
        return "\n".join(lines)

    @staticmethod
    def _code_text(files: Dict[str, str]) -> str:
        text = "".join(f"=== FILE: {f} ===\n{src}\n=== END FILE ===\n" for f, src in files.items())
        return text[:MAX_CODE_CHARS] + ("\n[code truncated]" if len(text) > MAX_CODE_CHARS else "")

    def _write(self, res, workspace: str) -> List[str]:
        blocks = parse_delimiter_blocks(getattr(res, "text", "") or "")
        if not blocks and isinstance(getattr(res, "parsed_json", None), dict) and "file_contents" in res.parsed_json:
            blocks = res.parsed_json
        written = []
        for name, code in ((blocks or {}).get("file_contents", {}) or {}).items():
            rel = _safe_rel_path(name)
            if not rel or not isinstance(code, str):
                continue
            path = os.path.join(workspace, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(code)
            written.append(rel)
        return written

    def run_sprint(self, requirement, plan, sprint_ids, done_ids, uml, workspace, run_id, model, sprint_no):
        stories = plan["stories"]
        sprint_txt = self._stories_text(stories, sprint_ids)
        # UMLBot forward design
        uml_res = self._call("icoder_umlbot", UMLBOT_PROMPT,
                             f"Requirement:\n{requirement}\n\nUser stories of this Sprint:\n{sprint_txt}\n\n"
                             f"Existing design:\n{uml or '(none)'}", run_id, model)
        new_uml = "\n".join(re.findall(r"@startuml.*?@enduml", getattr(uml_res, "text", "") or "", re.S)) or (getattr(uml_res, "text", "") or "")
        uml = new_uml.strip() or uml
        # DevBot
        context = (f"Requirement:\n{requirement}\n\nUser stories already implemented:\n"
                   f"{self._stories_text(stories, done_ids) or '(none)'}\n\nUser stories of this Sprint:\n{sprint_txt}\n\n"
                   f"UML design:\n{uml}\n")
        files = read_project(workspace)
        dev = self._call("icoder_devbot", DEVBOT_PROMPT,
                         context + f"\nExisting code:\n{self._code_text(files) if files else '(none)'}", run_id, model)
        self._write(dev, workspace)
        test_feedback = None
        for i in range(1, self.k_max + 1):
            files = read_project(workspace)
            graph = dependency_graph(files)
            devs = design_deviations(design_structure(uml), code_structure(files))
            holes = placeholders(files)
            evidence = {
                "dependency_graph": graph["edges"], "cycles": graph["cycles"], "syntax_errors": graph["syntax_errors"],
                "design_deviations": devs[:20], "placeholders": holes[:20],
            }
            review_input = (context + f"\nCode:\n{self._code_text(files)}\n\nAnalysis:\n{json.dumps(evidence, indent=1)}\n"
                            + (f"\nTest result (the program failed):\n{test_feedback}\n" if test_feedback else ""))
            rev = self._call("icoder_reviewbot", REVIEWBOT_PROMPT, review_input, run_id, model)
            data = _json_from(rev)
            if data and str(data.get("decision", "")).upper() in ("PASS", "REVISE"):
                comments = [str(c) for c in (data.get("comments") or [])]
                d_i = 1 if str(data["decision"]).upper() == "REVISE" else 0
            else:  # unreadable review: fall back to the deterministic findings
                comments = graph["syntax_errors"] + holes + devs
                d_i = 1 if comments else 0
            if test_feedback and d_i == 0:  # a failed test must lead to a revision (eq. 5, second case)
                d_i, comments = 1, comments + [f"The program fails when run: {test_feedback}"]
            step = {"sprint": sprint_no, "iteration": i, "D": d_i, "T": None, "comments": len(comments)}
            if d_i == 0:
                ok, detail = run_test(workspace)
                step["T"] = int(ok)
                self.trace.append(step)
                if ok:
                    return uml, "PASSED"
                test_feedback = detail
                continue  # back to the review stage (secondary feedback loop)
            self.trace.append(step)
            if i == self.k_max:
                break
            fix = self._call("icoder_devbot", DEVBOT_PROMPT,
                             context + f"\nExisting code:\n{self._code_text(files)}\n\nReview comments to fix:\n"
                             + "\n".join(f"- {c}" for c in comments)
                             + (f"\n\nTest result:\n{test_feedback}" if test_feedback else ""), run_id, model)
            self._write(fix, workspace)
            test_feedback = None
        return uml, "MAX_ITERATIONS"

    def run(self, requirement: str, run_id: Optional[str] = None, model: Optional[str] = None,
            workspace_base: str = "./eval/workspaces", max_tokens: Optional[int] = None) -> Dict[str, Any]:
        run_id = run_id or f"icoder_{uuid.uuid4().hex[:8]}"
        workspace = os.path.abspath(os.path.join(workspace_base, run_id))
        os.makedirs(workspace, exist_ok=True)
        is_fake = isinstance(self.llm, FakeLLMProvider) or model == "fake"
        self._upsert_run(run_id, model or "fake", workspace, "RUNNING", is_fake, started=datetime.utcnow())
        status, error, sprint_results = "COMPLETED", None, []
        plan = None
        try:
            plan = self.plan(requirement, run_id, model)
            uml, done = "", []
            for n, sprint_ids in enumerate(plan["sprints"], 1):
                uml, outcome = self.run_sprint(requirement, plan, sprint_ids, done, uml, workspace, run_id, model, n)
                sprint_results.append(outcome)
                done += sprint_ids
            if not read_project(workspace) and not os.listdir(workspace):
                error = "no files could be parsed from the model output"  # scored as a quality failure
        except TokenCapExceededError as exc:
            # The per-run token cap is the same for every system; keep the code written so far.
            error = f"token cap reached: {exc}"
        except Exception as exc:  # provider / quota errors: the runner treats these as FAILED
            status, error = "FAILED", f"{type(exc).__name__}: {exc}"
        self._upsert_run(run_id, model or "fake", workspace,
                         "SIMULATION_ONLY" if is_fake and status == "COMPLETED" else status,
                         is_fake, finished=datetime.utcnow(), failure=error)
        return {
            "run_id": run_id, "workspace_path": workspace, "status": status, "error": error,
            "files": sorted(read_project(workspace)), "sprints": len(plan["sprints"]) if plan else 0,
            "sprint_results": sprint_results, "trace": self.trace,
            "iterations": len(self.trace), "complexity": (plan or {}).get("complexity"),
            "totals": token_logger.get_run_totals(run_id),
        }

    @staticmethod
    def _upsert_run(run_id, model, workspace, status, is_fake, started=None, finished=None, failure=None):
        try:
            from mas.db.models import Run
            from mas.db.session import get_session, init_db
            init_db()
            with get_session() as s:
                row = s.query(Run).filter(Run.run_id == run_id).first()
                if not row:
                    row = Run(run_id=run_id, system=SYSTEM_ID, model=model, actual_model=model,
                              execution_mode="SIMULATED" if is_fake else "LIVE_API",
                              token_provenance="SIMULATED" if is_fake else "PROVIDER_REPORTED",
                              workspace_path=workspace, status=status, started_at=started or datetime.utcnow())
                    s.add(row)
                else:
                    row.status = status
                if finished:
                    row.finished_at = finished
                if failure:
                    row.failure_reason = failure
                s.commit()
        except Exception:
            pass

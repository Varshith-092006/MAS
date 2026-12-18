"""Manager Agent: Normalizes requirements and invokes ComplexityRouter."""

from typing import Dict, Optional
import uuid

from mas.agents.base import BaseAgent
from mas.agents.router import ComplexityRouter
from mas.core.schemas import TaskPlan
from mas.core.state import MASState
from mas.core.events import event_logger


def feature_checklist_enabled() -> bool:
    """quality_improvements.feature_checklist in config.yaml (DEC-061); on by default."""
    try:
        from mas.core.config import get_config
        return bool(get_config().get("quality_improvements", {}).get("feature_checklist", True))
    except Exception:
        return True


# DEC-061: generic instruction (no task-specific words); the code names are checked in the code later.
FEATURE_STEP = (
    "5. List the user-visible features the requirement asks for (3 to 8) in 'features'. Each feature is "
    "{\"name\": short description, \"code_name\": snake_case function name of 2 to 4 words that will implement it}.\n"
)


class ManagerAgent(BaseAgent):
    """Initializes the task, coordinates complexity routing, and emits TaskPlan."""

    def __init__(self, llm, router: Optional[ComplexityRouter] = None, **kwargs):
        super().__init__(name="manager", llm=llm, **kwargs)
        self.router = router or ComplexityRouter(threshold=4)

    def run(self, state: MASState) -> MASState:
        run_id = state.get("run_id", str(uuid.uuid4()))
        raw_req = state.get("requirement", "")

        event_logger.emit(
            run_id=run_id,
            agent="manager",
            event="agent_started",
            summary=f"Normalizing requirement and determining complexity for run {run_id}",
        )

        # Zero LLM call deterministic routing
        label, score, features = self.router.route(raw_req)

        state["complexity"] = label
        state["complexity_score"] = score
        state["router_features"] = features

        checklist = feature_checklist_enabled()

        def produce_plan(feedback=None):
            # Manager normalizes requirement into TaskPlan
            # For deterministic / fake LLM, produce plan directly or call llm
            messages = [
                {
                    "role": "system",
                    "content": (
                        "You are ManagerAgent. Clean and normalize the software requirement into a structured TaskPlan.\n"
                        "Mandatory responsibilities:\n"
                        "1. Translate task description into explicit requirements and objectively testable acceptance criteria.\n"
                        "2. Identify ambiguities or missing constraints explicitly in 'ambiguities' rather than inventing unstated requirements.\n"
                        "3. Specify all required source files (must include main.py or app.py as the primary entry point).\n"
                        "4. For command-line tools or solvers, explicitly include acceptance criteria requiring '--help' and zero-argument runs to exit cleanly with exit code 0.\n"
                        + (FEATURE_STEP if checklist else "")
                        + f"{6 if checklist else 5}. Return a valid TaskPlan JSON with keys: id, task_id, name, description, complexity, files, sprint_goals, acceptance_criteria, "
                        + ("features, " if checklist else "")
                        + "ambiguities. Keep descriptions and acceptance criteria clear, direct, and concise to ensure the complete JSON object finishes without truncation."
                    ),
                },
                {"role": "user", "content": f"Requirement: {raw_req}\nDetermined Complexity: {label} (Score: {score})\nFeedback: {feedback or 'None'}"},
            ]
            target_model = state.get("model") or getattr(self.llm, "default_model", None)
            result = self.llm.generate(
                messages=messages,
                model=target_model,
                response_schema=TaskPlan,
                run_id=run_id,
                agent_name="manager",
                max_tokens=3500,
            )
            data = result.parsed_json
            if not data and result.text:
                from mas.core.llm import extract_json
                data = extract_json(result.text)

            if data and isinstance(data, dict):
                data = dict(data)
                data["complexity"] = label
                if not data.get("id"):
                    data["id"] = f"plan-{uuid.uuid4().hex[:8]}"
                if not data.get("task_id"):
                    data["task_id"] = state.get("task_id", "custom")
                if not data.get("name"):
                    data["name"] = raw_req[:40].strip()
                if not data.get("description"):
                    data["description"] = raw_req.strip()
                if not data.get("acceptance_criteria"):
                    data["acceptance_criteria"] = [
                        f"Execute functionality matching: {raw_req[:60].strip()}",
                        "Main entry point runs standalone and terminates cleanly with exit code 0",
                    ]
                if "ambiguities" not in data:
                    data["ambiguities"] = []
                if not checklist:
                    data["features"] = []
                return data

            # Return error payload to trigger produce_valid_artifact retry mechanism
            return {
                "error": "Manager LLM output could not be parsed as TaskPlan JSON. Return a valid JSON object matching the TaskPlan schema."
            }

        plan: TaskPlan = self.produce_valid_artifact("TaskPlan", produce_plan, state, TaskPlan)

        state["artifacts"]["TaskPlan"] = plan.model_dump()

        event_logger.emit(
            run_id=run_id,
            agent="manager",
            event="agent_completed",
            summary=f"Manager normalized requirement. Route: {label} (Score: {score})",
        )

        return state

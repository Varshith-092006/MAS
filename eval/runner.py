"""Evaluation runner for benchmark experiments, dry runs, pilots, and ablations."""

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
import time
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

sys.path.insert(0, os.path.abspath("."))
os.environ["MAS_ALLOW_SUBPROCESS_SANDBOX"] = "1"

from eval.chatdev_adapter import ChatDevAdapter
from eval.neutral_evaluator import NeutralEvaluator
from eval.reports import export_results_csv, generate_stats_markdown_report
from eval.scorers.icoder_metrics import is_embedding_available
from eval.srdd_loader import load_srdd_benchmark_tasks, save_and_persist_tasks
from eval.task_text import CLI_CONTRACT_SUFFIX, get_augmented_requirement
from eval.telemetry import get_agent_breakdown
from mas.core.llm import FakeLLMProvider, OpenRouterProvider, token_logger
from mas.core.workflow import MASWorkflow, generate_artifacts_manifest
from mas.db.models import Evaluation, Run
from mas.db.session import get_session, init_db


MANIFEST_FILE = os.path.abspath("eval/benchmark_manifest.json")


# Where generated projects are written. Tests point this at a temporary folder.
WORKSPACE_BASE = "./eval/workspaces"


def load_benchmark_manifest(manifest_path: Optional[str] = None) -> Dict[str, Any]:
    """Loads the persistent benchmark execution manifest."""
    target = manifest_path or MANIFEST_FILE
    if os.path.exists(target):
        try:
            with open(target, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "version": "1.0",
        "benchmark": "srdd20",
        "last_updated_utc": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runs": [],
        "summary": {
            "total_canonical_tasks": 20,
            "required_repeats": 3,
            "completed_paired_repeats": 0,
            "mas_completed_runs": 0,
            "chatdev_completed_runs": 0,
        },
    }


def resolve_attempt_run_id(
    prefix: str,
    system: str,
    task_id: str,
    repeat_no: int,
    start_attempt: Optional[int] = None,
) -> str:
    """Resolves an attempt-scoped run ID ensuring historical attempts are preserved."""
    canonical_id = f"{prefix}{system}_{task_id}_r{repeat_no}"
    # The manifest keeps every attempt ever made, even when its database row was removed (DEC-052),
    # so an ID is free only if neither holds it (DEC-055). Reusing an ID would overwrite history.
    try:
        manifest_ids = {r.get("run_id") for r in load_benchmark_manifest(MANIFEST_FILE).get("runs", [])}
    except Exception:
        manifest_ids = set()
    try:
        with get_session() as session:
            def taken(rid: str) -> bool:
                return rid in manifest_ids or session.query(Run).filter(Run.run_id == rid).first() is not None
            if not taken(canonical_id) and not start_attempt:
                return canonical_id
            attempt = start_attempt if start_attempt is not None else 2
            while True:
                candidate = f"{canonical_id}_attempt{attempt}"
                if not taken(candidate):
                    return candidate
                attempt += 1
    except Exception:
        return canonical_id


def current_series() -> str:
    """The active benchmark series from config.yaml (benchmark.series); 'v1' if unset (DEC-044)."""
    try:
        from mas.core.config import get_config
        return str((get_config().get("benchmark") or {}).get("series") or "v1")
    except Exception:
        return "v1"


# DEC-048: requests one task may need per system, from the observed maxima (MAS 11 calls, ChatDev 15,
# single 1) plus headroom for transient-error retries, which also count against the daily budget.
# icoder (DEC-056): 1 RABot + up to 3 Sprints x (UMLBot + DevBot + up to 3 ReviewBot + 2 fixes) = 22, plus retries.
TASK_REQUEST_RESERVE = {"mas": 16, "chatdev": 18, "single": 3, "icoder": 26}


def budget_allows_task(governor: Any, pending_systems: List[str]) -> Tuple[bool, int, int]:
    """(ok, remaining, needed): whether today's remaining requests cover one task for the pending systems."""
    need = sum(TASK_REQUEST_RESERVE.get(s, 16) for s in pending_systems)
    remaining = int(governor.get_ledger_stats().get("remaining_internal_attempts", 0))
    return (need == 0 or remaining >= need), remaining, need


def update_benchmark_manifest(
    records: List[Dict[str, Any]],
    manifest_path: Optional[str] = None,
    canonical_task_ids: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Persistently updates the benchmark manifest with new run records."""
    target_path = manifest_path or MANIFEST_FILE
    manifest = load_benchmark_manifest(target_path)
    existing_runs = {r["run_id"]: r for r in manifest.get("runs", [])}

    try:
        from mas.core.config import get_config
        token_cap = get_config().get("limits", {}).get("max_tokens_per_run", 100000)
    except Exception:
        token_cap = 100000

    for rec in records:
        run_id = rec["run_id"]
        existing_runs[run_id] = rec

    runs_list = list(existing_runs.values())

    # 1. Classify failure and determine official status per (task_id, system, repeat_no, ablation)
    def extract_attempt(run_id: str) -> int:
        if not run_id:
            return 1
        if "_attempt" in run_id:
            try:
                return int(run_id.split("_attempt")[-1])
            except ValueError:
                return 1
        return 1

    for r in runs_list:
        st = r.get("status")
        err = r.get("error") or r.get("failure_reason")
        if st in ("COMPLETED", "COMPLETED_QUALITY_GATE", "SIMULATION_ONLY"):
            r["failure_classification"] = "SUCCESS"
        elif r.get("is_live_benchmark") and not (r.get("tokens") or 0) and not (r.get("llm_calls") or 0):
            # The model produced nothing at all, so there is no output to judge (DEC-043).
            r["failure_classification"] = "INFRA_ERROR"
        else:
            r["failure_classification"] = classify_failure(status=st, error_msg=err)

    from collections import defaultdict
    groups = defaultdict(list)
    for r in runs_list:
        if r.get("status") == "SIMULATION_ONLY" or r.get("execution_mode") == "SIMULATED":
            r["official"] = False
            r["retry_reason"] = "SIMULATION_ONLY"
            continue
        # Scoped by model (DEC-043): runs on an older model must never hold the official
        # slot for the pinned benchmark model.
        key = (
            r.get("task_id"),
            r.get("system"),
            r.get("repeat_no", 1),
            r.get("ablation", "A0"),
            str(r.get("model") or "").lower(),
            str(r.get("series") or "v1"),
        )
        groups[key].append(r)

    for key, group in groups.items():
        group.sort(key=lambda x: (extract_attempt(x.get("run_id", "")), x.get("timestamp_utc", "")))
        official_assigned = False
        for r in group:
            cls = r.get("failure_classification")
            if not official_assigned:
                if cls == "INFRA_ERROR":
                    r["official"] = False
                    if not r.get("retry_reason") or r.get("retry_reason") == "Subsequent attempt after official result":
                        r["retry_reason"] = f"INFRA_ERROR: {r.get('error') or r.get('status')}"
                else:
                    r["official"] = True
                    r["retry_reason"] = None
                    official_assigned = True
                    if cls == "QUALITY_FAILURE":
                        r["quality"] = 0.0
                        r["quality_per_1k_tokens"] = 0.0
            else:
                r["official"] = False
                if not r.get("retry_reason"):
                    r["retry_reason"] = "Subsequent attempt after official result"

    # Map pairs by (task_id, repeat_no), prioritizing compliant COMPLETED LIVE_API runs (<= 60,000 tokens) over FAILED/STOPPED/SIMULATED
    by_pair: Dict[Any, Dict[str, Any]] = {}
    for r in runs_list:
        key = (r.get("task_id"), r.get("repeat_no"))
        s_name = r.get("system")
        if key not in by_pair:
            by_pair[key] = {}
        prev = by_pair[key].get(s_name)
        r_is_compliant = (
            r.get("status") in ("COMPLETED", "COMPLETED_QUALITY_GATE")
            and r.get("execution_mode") == "LIVE_API"
            and (r.get("tokens") or 0) <= token_cap
        )
        prev_is_compliant = (
            prev is not None
            and prev.get("status") in ("COMPLETED", "COMPLETED_QUALITY_GATE")
            and prev.get("execution_mode") == "LIVE_API"
            and (prev.get("tokens") or 0) <= token_cap
        )
        if prev is None:
            by_pair[key][s_name] = r
        elif not prev_is_compliant and r_is_compliant:
            by_pair[key][s_name] = r
        elif prev_is_compliant and r_is_compliant:
            prev_attempt = 1
            cur_attempt = 1
            if "_attempt" in prev.get("run_id", ""):
                try:
                    prev_attempt = int(prev.get("run_id", "").split("_attempt")[-1])
                except ValueError:
                    pass
            if "_attempt" in r.get("run_id", ""):
                try:
                    cur_attempt = int(r.get("run_id", "").split("_attempt")[-1])
                except ValueError:
                    pass
            if cur_attempt >= prev_attempt:
                by_pair[key][s_name] = r

    for r in runs_list:
        r["is_paired_complete"] = False
        r["paired_counterpart_run_id"] = None

    for key, sys_dict in by_pair.items():
        has_mas = (
            "mas" in sys_dict
            and sys_dict["mas"].get("status") in ("COMPLETED", "COMPLETED_QUALITY_GATE")
            and sys_dict["mas"].get("execution_mode") == "LIVE_API"
            and (sys_dict["mas"].get("tokens") or 0) <= token_cap
        )
        has_cd = (
            "chatdev" in sys_dict
            and sys_dict["chatdev"].get("status") in ("COMPLETED", "COMPLETED_QUALITY_GATE")
            and sys_dict["chatdev"].get("execution_mode") == "LIVE_API"
            and (sys_dict["chatdev"].get("tokens") or 0) <= token_cap
        )
        is_paired = has_mas and has_cd
        if is_paired:
            sys_dict["mas"]["is_paired_complete"] = True
            sys_dict["chatdev"]["is_paired_complete"] = True
            sys_dict["mas"]["paired_counterpart_run_id"] = sys_dict["chatdev"]["run_id"]
            sys_dict["chatdev"]["paired_counterpart_run_id"] = sys_dict["mas"]["run_id"]

    if canonical_task_ids is None:
        canonical_task_ids = set()
        is_production_manifest = (os.path.abspath(target_path) == os.path.abspath(MANIFEST_FILE))
        if is_production_manifest:
            # DEC-044: the benchmark runs on eval/tasks_v2.json; reading only the old tasks.json
            # mislabelled v2 tasks as "non-canonical test runs" in the summary.
            for rel in ("eval/tasks.json", "eval/tasks_v2.json", "eval/tasks_heldout_v4.json"):  # DEC-062
                tasks_file = os.path.abspath(rel)
                if os.path.exists(tasks_file):
                    try:
                        with open(tasks_file, "r", encoding="utf-8") as tf:
                            tasks_data = json.load(tf)
                            canonical_task_ids |= {t["task_id"] for t in tasks_data if "task_id" in t}
                    except Exception:
                        pass

    paired_count = sum(
        1
        for k, v in by_pair.items()
        if (not canonical_task_ids or k[0] in canonical_task_ids)
        and "mas" in v
        and "chatdev" in v
        and v["mas"].get("status") in ("COMPLETED", "COMPLETED_QUALITY_GATE")
        and v["mas"].get("execution_mode") == "LIVE_API"
        and (v["mas"].get("tokens") or 0) <= token_cap
        and v["chatdev"].get("status") in ("COMPLETED", "COMPLETED_QUALITY_GATE")
        and v["chatdev"].get("execution_mode") == "LIVE_API"
        and (v["chatdev"].get("tokens") or 0) <= token_cap
    )
    mas_live_count = len({
        (r.get("task_id"), r.get("repeat_no"))
        for r in runs_list
        if (not canonical_task_ids or r.get("task_id") in canonical_task_ids)
        and r.get("system") == "mas"
        and r.get("status") in ("COMPLETED", "COMPLETED_QUALITY_GATE")
        and r.get("execution_mode") == "LIVE_API"
        and (r.get("tokens") or 0) <= token_cap
    })
    cd_live_count = len({
        (r.get("task_id"), r.get("repeat_no"))
        for r in runs_list
        if (not canonical_task_ids or r.get("task_id") in canonical_task_ids)
        and r.get("system") == "chatdev"
        and r.get("status") in ("COMPLETED", "COMPLETED_QUALITY_GATE")
        and r.get("execution_mode") == "LIVE_API"
        and (r.get("tokens") or 0) <= token_cap
    })
    sim_count = sum(
        1 for r in runs_list if r.get("status") == "SIMULATION_ONLY" or r.get("execution_mode") == "SIMULATED"
    )
    non_canonical_count = sum(
        1 for r in runs_list if canonical_task_ids and r.get("task_id") not in canonical_task_ids
    )

    manifest["last_updated_utc"] = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest["runs"] = runs_list
    manifest["summary"] = {
        "total_canonical_tasks": len(canonical_task_ids) or 20,
        "required_repeats": 3,
        "completed_paired_repeats": paired_count,
        "mas_completed_live_runs": mas_live_count,
        "chatdev_completed_live_runs": cd_live_count,
        "simulation_runs_excluded": sim_count,
        "non_canonical_test_runs_excluded": non_canonical_count,
        "semantics_note": "mas_completed_live_runs and chatdev_completed_live_runs strictly count COMPLETED live runs under canonical SRDD-20 task definitions within the 60,000 token cap. Failed, stopped, over-budget, simulated, and non-canonical test fixture runs are excluded.",
    }

    os.makedirs(os.path.dirname(target_path) or ".", exist_ok=True)
    with open(target_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    return manifest


def start_proxy_daemon_if_needed(port: int = 8089):
    """Starts local logging proxy in a daemon thread if not already running."""
    import requests
    import threading
    try:
        r = requests.get(f"http://127.0.0.1:{port}/health", timeout=1)
        if r.status_code == 200:
            return
    except Exception:
        pass

    try:
        import uvicorn
        from mas.core.proxy import proxy_app

        def _serve():
            uvicorn.run(proxy_app, host="127.0.0.1", port=port, log_level="warning")

        t = threading.Thread(target=_serve, daemon=True)
        t.start()
        time.sleep(1.5)
    except Exception as e:
        print(f"[Proxy Warning] Could not start proxy daemon on port {port}: {e}")


def classify_failure(
    exc: Optional[Exception] = None,
    status: Optional[str] = None,
    error_msg: Optional[str] = None,
) -> str:
    """Classifies a failed run into INFRA_ERROR or QUALITY_FAILURE.

    INFRA_ERROR: 429, 5xx, timeout, model mismatch, daily limit reached.
    QUALITY_FAILURE: bad parse, no runnable code, budget ceiling, missing artifacts.
    """
    text = f"{str(exc) if exc else ''} {status or ''} {error_msg or ''}".lower()
    infra_markers = [
        "429", "rate limit", "daily ceiling", "daily transmissions", "model mismatch",
        "500", "502", "503", "504", "timeout", "connecterror", "connection refused",
        "stopped_provider_quota", "stopped_daily_ceiling", "modelmismatcherror",
        "dailytransmissionsceilingexceedederror", "quota",
        # Provider rejected the request itself (bad payload, auth, unknown model): a setup
        # error on our side, never a judgement of generated code (DEC-043).
        "(400)", "error 400", "error_400", "invalid_argument", "invalid json payload",
        "(401)", "error 401", "error_401", "unauthenticated",
        "(403)", "error 403", "error_403", "permission_denied",
        "(404)", "error 404", "error_404",
    ]
    if any(m in text for m in infra_markers):
        return "INFRA_ERROR"
    return "QUALITY_FAILURE"


def count_code_loc(workspace_path: str) -> int:
    """Counts non-empty, non-comment lines of code in Python source files (excluding tests)."""
    if not workspace_path or not os.path.exists(workspace_path):
        return 0
    total_loc = 0
    for root, _, files in os.walk(workspace_path):
        for f in files:
            if f.endswith(".py"):
                lower_f = f.lower()
                if lower_f.startswith("test") or lower_f.endswith("_test.py") or "test" in root.lower().split(os.sep):
                    continue
                file_path = os.path.join(root, f)
                try:
                    with open(file_path, "r", encoding="utf-8", errors="replace") as fp:
                        for line in fp:
                            line_str = line.strip()
                            if line_str and not line_str.startswith("#"):
                                total_loc += 1
                except Exception:
                    pass
    return total_loc


class EvaluationRunner:
    """Manages execution of benchmark matrices, ablations, and dry runs."""

    def __init__(
        self,
        tasks_path: str = "eval/tasks.json",
        results_path: str = "results.csv",
        llm=None,
    ):
        self.tasks_path = tasks_path
        self.results_path = results_path
        self.llm = llm or FakeLLMProvider()
        self.evaluator = NeutralEvaluator()

    def load_tasks(self, tasks_file: Optional[str] = None) -> List[Dict[str, Any]]:
        target_path = tasks_file or self.tasks_path
        if not os.path.exists(target_path):
            if target_path == self.tasks_path:
                save_and_persist_tasks(target_path)
            else:
                raise FileNotFoundError(f"Tasks specification file not found: {target_path}")
        with open(target_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def run_estimate(
        self,
        tasks_file: Optional[str] = None,
        task_count: Optional[int] = None,
        repeats: int = 1,
    ) -> Dict[str, Any]:
        """Prints expected requests, tokens, daily limits from config, effective daily cap, and days needed."""
        target_file = tasks_file or self.tasks_path
        tasks = self.load_tasks(tasks_file=target_file)
        if task_count:
            tasks = tasks[:task_count]

        total_tasks = len(tasks)
        total_pairs = total_tasks * repeats

        from mas.core.config import get_config
        cfg = get_config()
        p_cfg = cfg.get("provider", {})
        daily_req_limit = int(p_cfg.get("daily_request_limit", 500))
        safety_margin = float(p_cfg.get("safety_margin", 0.10))
        effective_daily_cap = int(daily_req_limit * (1.0 - safety_margin))
        quota_tz = p_cfg.get("quota_timezone", "America/Los_Angeles")

        reqs_per_pair = 25
        tokens_per_pair = 45000

        total_reqs = total_pairs * reqs_per_pair
        total_tokens = total_pairs * tokens_per_pair
        pairs_per_day = max(1, effective_daily_cap // reqs_per_pair)
        import math
        days_needed = math.ceil(total_pairs / pairs_per_day)

        print("\n" + "=" * 70)
        print("EMPIRICAL BENCHMARK RESOURCE & TIMELINE ESTIMATION")
        print("=" * 70)
        print(f"Tasks file:                {target_file}")
        print(f"Benchmark tasks:           {total_tasks}")
        print(f"Repeats per task:          {repeats}")
        print(f"Total MAS+ChatDev pairs:   {total_pairs}")
        print("-" * 70)
        print(f"Expected requests / pair:  {reqs_per_pair}")
        print(f"Expected tokens / pair:    {tokens_per_pair:,}")
        print(f"Total expected requests:   {total_reqs:,}")
        print(f"Total expected tokens:     {total_tokens:,}")
        print("-" * 70)
        print(f"Provider daily req limit:  {daily_req_limit}")
        print(f"Safety margin:             {int(safety_margin * 100)}%")
        print(f"Effective daily cap:       {effective_daily_cap} requests / day")
        print(f"Quota reset timezone:      {quota_tz} (midnight local)")
        print(f"Expected throughput:       about {pairs_per_day} pairs per day")
        print(f"Estimated timeline:        about {days_needed} days for {total_tasks} tasks")
        print("=" * 70 + "\n")

        return {
            "total_tasks": total_tasks,
            "total_pairs": total_pairs,
            "reqs_per_pair": reqs_per_pair,
            "tokens_per_pair": tokens_per_pair,
            "effective_daily_cap": effective_daily_cap,
            "pairs_per_day": pairs_per_day,
            "days_needed": days_needed,
            "total_expected_requests": total_reqs,
            "total_expected_tokens": total_tokens,
        }

    def run_preflight(self, allow_openrouter: bool = False) -> bool:
        """Executes offline preflight checklist across repo, keys, model, embedder, proxy, and quota.

        Uses eval.provider_config for provider detection, precedence, and safety validation.
        Never prints the API key value or any part of it.
        """
        from eval.provider_config import resolve_provider_settings, validate_key_only, validate_for_live_run

        print("\n" + "=" * 70)
        print("MAS BENCHMARK PREFLIGHT VERIFICATION (OFFLINE CHECKLIST)")
        print("=" * 70)
        all_passed = True

        # Resolve provider settings once using the precedence rules.
        settings = resolve_provider_settings()

        # Print provider context (safe — no key content).
        print(f"[INFO] Provider type:            {settings.provider_type} ({settings.host})")
        print(f"[INFO] Base URL:                 {settings.base_url or '(unset)'}")
        print(f"[INFO] BENCH_MODEL:              {settings.bench_model or '(unset)'}")
        print(f"[INFO] Settings source:          {settings.source}")
        if settings.bench_model_has_google_prefix():
            print(f"[WARN] BENCH_MODEL has 'google/' prefix — Gemini endpoint uses bare IDs, e.g. 'gemini-3.5-flash-lite'")

        # 1. ChatDev submodule commit check
        expected_commit = "c1c31e28864df6b8b0394683b8286436ce41b5ce"
        chatdev_dir = os.path.abspath("./external/ChatDev")
        chatdev_ok = False
        chatdev_actual = "NOT_FOUND"
        if os.path.exists(chatdev_dir):
            try:
                res = subprocess.run(
                    ["git", "rev-parse", "HEAD"],
                    cwd=chatdev_dir,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                if res.returncode == 0:
                    chatdev_actual = res.stdout.strip()
                    chatdev_ok = chatdev_actual.startswith(expected_commit) or expected_commit.startswith(chatdev_actual)
            except Exception as e:
                chatdev_actual = str(e)
        if chatdev_ok:
            print(f"[PASS] ChatDev Submodule:        Pinned at commit {expected_commit[:10]}")
        else:
            print(f"[FAIL] ChatDev Submodule:        Expected {expected_commit[:10]}, found {chatdev_actual[:10]}")
            all_passed = False

        # 2. Provider API key check — provider type, host, key length verdict (never print the key).
        key_ok, key_msgs = validate_key_only(settings)
        for msg in key_msgs:
            print(f"       {msg}" if not msg.startswith("[") else f"{msg}")
        if not key_ok:
            all_passed = False

        # 3. Provider-level and model safety checks (same logic as before a live run).
        live_ok, live_msgs = validate_for_live_run(settings, allow_openrouter=allow_openrouter)
        for msg in live_msgs:
            if msg.startswith("[FAIL]"):
                print(msg)
                all_passed = False
            elif msg.startswith("[WARN]"):
                print(msg)
            else:
                print(msg)
        if live_ok:
            # Print the PASS for model only if key passed too (avoid double-printing errors)
            if key_ok:
                model_display = settings.bench_model_normalized() or settings.bench_model
                print(f"[PASS] Pinned Benchmark Model:   {model_display}")
        else:
            all_passed = False

        # 4. Embedder check
        embedder_ok = False
        emb_dim = 0
        embedder_err = ""
        try:
            from eval.scorers.icoder_metrics import is_embedding_available, get_embedding_model
            if is_embedding_available():
                m = get_embedding_model()
                emb = m.encode("Preflight embedder verification sentence.")
                if emb is not None and len(emb) > 0:
                    embedder_ok = True
                    emb_dim = len(emb)
            else:
                embedder_err = "SentenceTransformer unavailable in environment; using lexical consistency"
        except Exception as e:
            embedder_err = str(e)
        if embedder_ok:
            print(f"[PASS] Embedder Engine:          Operational offline (dimension={emb_dim})")
        else:
            print(f"[WARN] Embedder Engine:          {embedder_err}")

        # 5. Proxy start and stop check
        proxy_ok = False
        try:
            import uvicorn
            import threading
            import httpx
            import time
            from mas.core.proxy import proxy_app

            class ServerThread(threading.Thread):
                def __init__(self, app, host="127.0.0.1", port=8089):
                    super().__init__(daemon=True)
                    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
                    self.server = uvicorn.Server(config)

                def run(self):
                    self.server.run()

                def stop(self):
                    self.server.should_exit = True

            srv = ServerThread(proxy_app, port=8089)
            srv.start()
            time.sleep(0.6)
            try:
                resp = httpx.get("http://127.0.0.1:8089/health", timeout=3.0)
                if resp.status_code == 200:
                    proxy_ok = True
            finally:
                srv.stop()
        except Exception as e:
            proxy_ok = False

        if proxy_ok:
            print(f"[PASS] Logging Proxy:            Can start and stop cleanly on port 8089")
        else:
            print(f"[FAIL] Logging Proxy:            Could not start/stop on port 8089")
            all_passed = False

        # 6. Daily quota check
        quota_ok = False
        try:
            from mas.core.governor import global_governor as governor
            stats = governor.get_ledger_stats()
            rem = stats.get("remaining_internal_attempts", 0)
            if rem >= 15:
                quota_ok = True
                print(f"[PASS] Daily Quota Remaining:    {rem} requests (>= 15 required)")
            else:
                print(f"[WARN] Daily Quota Remaining:    {rem} requests (< 15 required)")
        except Exception as e:
            print(f"[FAIL] Daily Quota Remaining:    Could not inspect governor ledger: {e}")
            all_passed = False

        print("-" * 70)
        if all_passed and quota_ok:
            print("PREFLIGHT STATUS: ALL CHECKS PASSED — READY FOR BENCHMARK")
        else:
            print("PREFLIGHT STATUS: ONE OR MORE CHECKS FAILED OR WARNED")
        print("=" * 70 + "\n")
        return all_passed and quota_ok

    def print_dry_run(self):
        """Displays planned 300 core runs and planning token envelope with ZERO model calls."""
        tasks = self.load_tasks()
        print("\n" + "=" * 70)
        print("MAS EMPIRICAL EVALUATION — DRY RUN SUMMARY (ZERO MODEL CALLS)")
        print("=" * 70)

        # 1. Main comparison
        main_tasks = tasks[:20]
        print(f"\n[1] MAIN BENCHMARK (GPT-4o)")
        print(f"    Tasks:   20 (Education: 4, Work: 4, Life: 4, Games: 4, Creation: 4)")
        print(f"    Systems: MAS (Reviewer: GPT-4o-mini), ChatDev")
        print(f"    Repeats: 3")
        print(f"    Runs:    20 tasks x 3 repeats x 2 systems = 120 model runs")

        # 2. Cheaper MAS
        print(f"\n[2] CHEAPER MAS ARM (GPT-4o-mini)")
        print(f"    Tasks:   20")
        print(f"    System:  MAS only")
        print(f"    Repeats: 3")
        print(f"    Runs:    20 tasks x 3 repeats = 60 model runs")

        # 3. Ablations
        ablation_tasks = tasks[:10]
        ablation_configs = [
            ("A1", "Router OFF (Always STRUCTURED)"),
            ("A2", "AST OFF (No dependency cycle/impact pruning)"),
            ("A3", "Context Slicing OFF (Resend full project each iteration)"),
            ("A4", "Cheap Reviewer OFF (Use GPT-4o for review)"),
            ("A5", "Adaptive Stop OFF (Always run MAX_ITERATIONS=3)"),
            ("A6", "UML/Sprint Always ON"),
        ]
        print(f"\n[3] ABLATION EXPERIMENTS (GPT-4o-mini)")
        print(f"    Tasks:   10 tasks (first 10 SRDD tasks)")
        print(f"    Configs: 6 configurations (A1 to A6)")
        print(f"    Repeats: 2")
        print(f"    Runs:    10 tasks x 2 repeats x 6 configs = 120 model runs")
        print(f"    * Note: A0 is reference row from existing first 2 MAS repeats (0 extra runs)")

        # Total runs
        total_runs = 120 + 60 + 120
        print("\n" + "-" * 70)
        print(f"TOTAL CORE EXPERIMENTAL RUNS = {total_runs}")
        print("-" * 70)

        # Planning token envelope
        gpt4o_envelope = 120 * 40_000
        gpt4o_mini_mas_envelope = 60 * 20_000
        gpt4o_mini_ablate_envelope = 120 * 20_000
        total_envelope = gpt4o_envelope + gpt4o_mini_mas_envelope + gpt4o_mini_ablate_envelope

        print("\nENGINEERING PLANNING TOKEN ENVELOPE (Engineering budget cap, not measured benchmark data):")
        print(f"  - GPT-4o Main (120 runs @ 40,000 cap):        {gpt4o_envelope:,} tokens ({gpt4o_envelope/1e6:.1f}M)")
        print(f"  - GPT-4o-mini MAS (60 runs @ 20,000 cap):      {gpt4o_mini_mas_envelope:,} tokens ({gpt4o_mini_mas_envelope/1e6:.1f}M)")
        print(f"  - GPT-4o-mini Ablate (120 runs @ 20,000 cap):  {gpt4o_mini_ablate_envelope:,} tokens ({gpt4o_mini_ablate_envelope/1e6:.1f}M)")
        print(f"  -------------------------------------------------------------")
        print(f"  TOTAL PLANNING ENVELOPE:                      {total_envelope:,} tokens ({total_envelope/1e6:.1f}M)")
        print("=" * 70 + "\n")

    def dry_run(
        self,
        tasks: Optional[List[Dict[str, Any]]] = None,
        repeats: int = 3,
        systems: Optional[List[str]] = None,
        models: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Calculates planned benchmark matrix and reports ZERO model calls."""
        task_list = tasks if tasks is not None else self.load_tasks()
        systems = systems or ["mas", "chatdev"]
        models = models or ["gpt-4o"]
        total_runs = len(task_list) * repeats * len(systems) * len(models)
        self.print_dry_run()
        return {
            "planned_runs": total_runs,
            "model_calls": 0,
            "systems": systems,
            "models": models,
            "repeats": repeats,
            "tasks_count": len(task_list),
        }

    def run_pilot(self, task_index: int = 0, model: str = "gpt-4o", use_fake: bool = True) -> Dict[str, Any]:
        """Runs the 1-task real or fake pilot for both MAS and ChatDev."""
        tasks = self.load_tasks()
        selected_task = tasks[task_index]
        print(f"\nRunning 1-Task Pilot on Task: {selected_task['name']} (ID: {selected_task['task_id']})")

        # 1. Run MAS
        timestamp = int(time.time())
        mas_run_id = f"pilot_mas_{selected_task['task_id']}_{timestamp}"
        llm = FakeLLMProvider() if use_fake else OpenRouterProvider(default_model=model)
        req = get_augmented_requirement(selected_task.get("description", ""))
        mas_workflow = MASWorkflow(llm=llm)
        mas_state = mas_workflow.run(
            requirement=req,
            task_id=selected_task["task_id"],
            model_name=model,
            run_id=mas_run_id,
            workspace_base=WORKSPACE_BASE,
        )

        # Neutral evaluation of MAS output
        mas_metrics = self.evaluator.evaluate_project(
            workspace_path=mas_state["workspace_path"],
            requirement=req,
            task_id=selected_task["task_id"],
            run_id=mas_run_id,
        )

        # 2. Run ChatDev
        cd_adapter = ChatDevAdapter(llm=llm)
        cd_task = dict(selected_task)
        cd_task["description"] = req
        cd_output = cd_adapter.run_task(
            task=cd_task,
            output_base_dir=WORKSPACE_BASE,
            model=model,
            run_id=f"pilot_chatdev_{selected_task['task_id']}_{timestamp}",
            use_fake=use_fake,
        )

        cd_metrics = self.evaluator.evaluate_project(
            workspace_path=cd_output["workspace_dir"],
            requirement=req,
            task_id=selected_task["task_id"],
            run_id=cd_output["run_id"],
        )

        mas_totals = token_logger.get_run_totals(mas_run_id)
        cd_totals = token_logger.get_run_totals(cd_output["run_id"])
        mas_tokens = mas_totals["total_tokens"]
        cd_tokens = cd_totals["total_tokens"]

        mas_q1k = round(mas_metrics["quality"] / (mas_tokens / 1000), 4) if (mas_tokens and mas_tokens > 0) else None
        cd_q1k = round(cd_metrics["quality"] / (cd_tokens / 1000), 4) if (cd_tokens and cd_tokens > 0) else None

        pilot_results = {
            "task_id": selected_task["task_id"],
            "task_name": selected_task["name"],
            "mas": {
                "run_id": mas_run_id,
                "tokens": mas_tokens,
                "quality": mas_metrics["quality"],
                "quality_per_1k_tokens": mas_q1k,
                "completeness": mas_metrics["completeness"],
                "executability": mas_metrics["executability"],
                "consistency": mas_metrics["consistency"],
            },
            "chatdev": {
                "run_id": cd_output["run_id"],
                "tokens": cd_tokens,
                "quality": cd_metrics["quality"],
                "quality_per_1k_tokens": cd_q1k,
                "completeness": cd_metrics["completeness"],
                "executability": cd_metrics["executability"],
                "consistency": cd_metrics["consistency"],
            },
        }

        print("\n" + "=" * 60)
        print("PILOT EXECUTION RESULTS:")
        mas_q1k_str = f"{mas_q1k:.4f}" if mas_q1k is not None else "N/A"
        cd_q1k_str = f"{cd_q1k:.4f}" if cd_q1k is not None else "N/A"
        print(f"MAS:     Tokens={mas_tokens}, Quality={mas_metrics['quality']:.3f}, Quality/1k={mas_q1k_str}")
        print(f"ChatDev: Tokens={cd_tokens}, Quality={cd_metrics['quality']:.3f}, Quality/1k={cd_q1k_str}")
        print("=" * 60 + "\n")



    def _run_single_agent(
        self,
        llm,
        req: str,
        t_id: str,
        t_name: str,
        model: str,
        r_num: int,
        ablation: str,
        run_id: str,
        eval_id: str,
        use_fake: bool,
        token_cap: int,
        system: str = "single",
    ) -> Dict[str, Any]:
        """Runs a baseline (the single-call agent, or the iCoder-style baseline of DEC-056) and scores it
        with the same frozen evaluator."""
        if system == "icoder":
            from mas.baselines.icoder_style import ICoderStyleBaseline as Baseline
        else:
            from mas.baselines.single_agent import SingleAgentBaseline as Baseline

        exec_mode = "SIMULATED" if use_fake else "LIVE_API"
        prov_mode = "SIMULATED" if use_fake else "PROVIDER_REPORTED"
        t_start = datetime.utcnow()
        out = Baseline(llm).run(requirement=req, run_id=run_id, model=model, workspace_base=WORKSPACE_BASE)
        t_end = datetime.utcnow()
        totals = token_logger.get_run_totals(run_id)
        tot_tok = totals.get("total_tokens", 0)

        status = "SIMULATION_ONLY" if use_fake else out["status"]
        if out["status"] == "FAILED":
            status = "FAILED"
        elif not use_fake and tot_tok > token_cap:
            status = "STOPPED_BUDGET_CEILING"
        ok = status in ("COMPLETED", "SIMULATION_ONLY")

        metrics: Dict[str, Any] = {}
        if ok:
            metrics = self.evaluator.evaluate_project(
                workspace_path=out["workspace_path"], requirement=req, task_id=t_id, run_id=run_id,
            )
        q = metrics.get("quality") if ok else None
        with get_session() as session:
            row = session.query(Run).filter(Run.run_id == run_id).first()
            if row:
                row.evaluation_id = eval_id
                row.task_id = t_id
                row.status = status
                session.commit()

        rec = {
            "run_id": run_id,
            "task_id": t_id,
            "task_name": t_name,
            "system": system,
            "model": model,
            "repeat_no": r_num,
            "ablation": ablation,
            "quality": q,
            "quality_per_1k_tokens": round(q / (tot_tok / 1000), 4) if (q is not None and tot_tok) else None,
            "completeness": metrics.get("completeness"),
            "executability": metrics.get("executability"),
            "consistency": metrics.get("consistency"),
            "consistency_method": metrics.get("consistency_method", "unavailable"),
            "shared_test": metrics.get("shared_test"),
            "ruff": metrics.get("ruff_violations"),
            "bandit": metrics.get("bandit_high"),
            "radon": metrics.get("radon_mi"),
            "tokens": tot_tok,
            "cost": 0.0 if use_fake else totals.get("estimated_cost", 0.0),
            "llm_calls": totals.get("llm_calls", 0),
            "wall_clock_seconds": round((t_end - t_start).total_seconds(), 2),
            "loc": count_code_loc(out["workspace_path"]) if ok else 0,
            "agent_breakdown": get_agent_breakdown(run_id),
            "status": status,
            "execution_mode": exec_mode if ok else status,
            "token_provenance": prov_mode,
            "is_live_benchmark": not use_fake,
            "timestamp_utc": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        if out.get("error"):
            rec["error"] = out["error"]
        if system == "icoder":
            rec["iterations"] = out.get("iterations")
            rec["sprints"] = out.get("sprints")
            rec["complexity"] = out.get("complexity")
        q_disp = f"{q:.4f}" if q is not None else "None"
        label = "ICODER: " if system == "icoder" else "SINGLE: "
        print(f"   [{status}] {label} Quality={q_disp} | Tokens={tot_tok} | Calls={rec['llm_calls']}")
        return rec

    def run_benchmark(
        self,
        task_count: int = 20,
        repeats: int = 1,
        repeat_no: int = 1,
        task_id: Optional[str] = None,
        model: str = "fake",
        use_fake: bool = True,
        systems: Optional[List[str]] = None,
        benchmark_name: str = "srdd20",
        attempt: Optional[int] = None,
        require_embeddings: bool = False,
        resume: bool = False,
        stop_at_budget: bool = False,
        tasks_file: Optional[str] = None,
        ablation: str = "A0",
    ) -> Dict[str, Any]:
        """Executes full benchmark evaluation across sampled SRDD tasks under identical conditions."""
        systems = systems or ["mas", "chatdev"]
        # Phase 8 fix: token_cap was referenced below (live path only) but never defined here,
        # so every normally finished live MAS/ChatDev run raised NameError and was saved FAILED.
        try:
            from mas.core.config import get_config
            token_cap = get_config().get("limits", {}).get("max_tokens_per_run", 100000)
        except Exception:
            token_cap = 100000
        all_tasks = self.load_tasks(tasks_file=tasks_file)
        if task_id:
            tasks = [t for t in all_tasks if t.get("task_id") == task_id]
            if not tasks:
                raise ValueError(f"Task ID '{task_id}' not found in canonical tasks specification.")
        else:
            tasks = all_tasks[:task_count]

        print("\n" + "=" * 70)
        print(f"STARTING EMPIRICAL BENCHMARK: {benchmark_name.upper()}")
        print(f"Tasks: {len(tasks)} | Systems: {systems} | Repeats: {repeats} (Start Repeat: {repeat_no}) | Model: {model}")
        print("=" * 70)

        # Embedding model check if required
        if require_embeddings and not use_fake:
            if not is_embedding_available():
                print("\n[FATAL] Embedding model unavailable and --require-embeddings was specified. Aborting live run.")
                sys.exit(1)

        from mas.core.governor import ProviderQuotaGovernor
        governor = ProviderQuotaGovernor()

        # Budget-aware governor check for live API runs
        if not use_fake:
            stats = governor.get_ledger_stats()
            batch_pairs = len(tasks) * repeats
            min_required_attempts = min(32, 22 * batch_pairs) if ("mas" in systems and "chatdev" in systems) else min(16, 10 * batch_pairs)
            remaining = stats.get("remaining_internal_attempts", 0)
            if remaining < min_required_attempts:
                print(f"\n[GOVERNOR HALT] Insufficient remaining daily transmissions for benchmark batch:")
                print(f"  Current quota day (America/Los_Angeles): {stats.get('utc_date')}")
                print(f"  Used attempts today: {stats.get('total_attributable_attempts')} / {stats.get('internal_daily_cap')}")
                print(f"  Remaining attempts: {remaining} (Minimum required with safety margin: {min_required_attempts})")
                print(f"  Execution safely stopped before ceiling breach.")
                print(f"  Quota resets at midnight America/Los_Angeles (08:00 UTC; 07:00 UTC in summer). Rerun with --resume then.")
                return {"status": "STOPPED_DAILY_CEILING", "stats": stats}

            if "chatdev" in systems:
                start_proxy_daemon_if_needed(port=8089)

        series = current_series()
        print(f"Benchmark series: {series}")

        # Resume index - skips tasks that already have an official row
        completed_keys: Set[Tuple[str, str, int, str]] = set()
        if resume:
            manifest = load_benchmark_manifest()
            for r in manifest.get("runs", []):
                same_model = str(r.get("model") or "").lower() == str(model or "").lower()
                same_model = same_model and str(r.get("series") or "v1") == series
                if same_model and (r.get("official") is True or str(r.get("official")).lower() == "true"):
                    completed_keys.add((
                        r.get("task_id"),
                        r.get("system"),
                        r.get("repeat_no", 1),
                        r.get("ablation", "A0"),
                    ))

        eval_id = f"eval_{int(time.time())}_{benchmark_name}_{os.urandom(3).hex()}"  # unique even within one second
        init_db()

        # Persist Evaluation record
        with get_session() as session:
            ev = Evaluation(
                evaluation_id=eval_id,
                benchmark=benchmark_name,
                repeat_no=repeats,
                ablation=ablation,
            )
            session.add(ev)
            session.commit()

        mas_records = []
        cd_records = []
        sa_records = []
        ic_records = []
        all_records = []

        llm = FakeLLMProvider() if use_fake else OpenRouterProvider(default_model=model)

        def _checkpoint(records):
            """Save finished runs after every run and before every task (DEC-055), so a stopped or killed runner never
            loses completed work and never re-runs it on resume."""
            if not records:
                return
            try:
                from eval.provider_config import resolve_provider_settings
                _p = "fake" if use_fake else resolve_provider_settings().provider_type
            except Exception:
                _p = "fake" if use_fake else "unknown"
            for _r in records:
                _r.setdefault("provider", _p)
                _r.setdefault("series", series)
            _m = update_benchmark_manifest(records)
            export_results_csv(_m.get("runs", []), self.results_path)

        budget_stopped = False
        for t_idx, task in enumerate(tasks):
            _checkpoint(all_records)
            if budget_stopped:
                break
            t_id = task.get("task_id", f"task_{t_idx+1:02d}")
            t_name = task.get("name", t_id)
            base_req = task.get("description", "")
            req = get_augmented_requirement(base_req)
            cd_task = dict(task)
            cd_task["description"] = req
            cat = task.get("category", "Creation")

            print(f"\n[{t_idx+1}/{len(tasks)}] Evaluating Task: {t_name} ({t_id}) [{cat}]")

            for r_num in range(repeat_no, repeat_no + repeats):
                prefix = "sim_" if use_fake else ""
                run_status = "SIMULATION_ONLY" if use_fake else "COMPLETED"
                exec_mode = "SIMULATED" if use_fake else "LIVE_API"
                prov_mode = "SIMULATED" if use_fake else "PROVIDER_REPORTED"

                # DEC-048: with --stop-at-budget, never start a task that today's quota cannot finish.
                if stop_at_budget and not use_fake:
                    pending = [s for s in systems if not (resume and (t_id, s, r_num, ablation) in completed_keys)]
                    ok, rem, need = budget_allows_task(governor, pending)
                    if not ok:
                        print(
                            f"   [BUDGET STOP] {rem} requests left today; this task may need up to {need} "
                            f"({', '.join(pending)}). Stopping cleanly. Rerun the same command with --resume "
                            f"after the daily quota resets (midnight America/Los_Angeles)."
                        )
                        budget_stopped = True
                        break

                # 1. Run MAS
                if "mas" in systems:
                    mas_key = (t_id, "mas", r_num, ablation)
                    if resume and mas_key in completed_keys:
                        print(f"   [SKIPPED] MAS: Task {t_id} repeat {r_num} (ablation={ablation}) already has official row on resume.")
                    else:
                        mas_run_id = resolve_attempt_run_id(prefix, "mas", t_id, r_num, start_attempt=attempt)
                        t_start = datetime.utcnow()
                        try:
                            workflow = MASWorkflow(llm=llm, ablation=ablation)
                            state = workflow.run(
                                requirement=req,
                                task_id=t_id,
                                model_name=model,
                                run_id=mas_run_id,
                                workspace_base=WORKSPACE_BASE,
                                ablation=ablation,
                            )
                            t_end = datetime.utcnow()

                            mas_metrics = self.evaluator.evaluate_project(
                                workspace_path=state["workspace_path"],
                                requirement=req,
                                task_id=t_id,
                                run_id=mas_run_id,
                            )
                            totals = token_logger.get_run_totals(mas_run_id)
                            tot_tok = totals["total_tokens"]
                            q = mas_metrics["quality"]
                            q1k = round(q / (tot_tok / 1000), 4) if (q is not None and tot_tok and tot_tok > 0) else None
                            mas_manifest = generate_artifacts_manifest(state["workspace_path"])
                            mas_cost = 0.0 if use_fake else totals["estimated_cost"]

                            st_status = state.get("status")
                            actual_mas_status = run_status
                            actual_mas_exec_mode = exec_mode
                            mas_failure_reason = None
                            if st_status in ("STOPPED_BUDGET_CEILING", "STOPPED_PROVIDER_QUOTA", "FAILED_INFRASTRUCTURE", "FAILED"):
                                actual_mas_status = st_status
                                actual_mas_exec_mode = st_status
                                mas_failure_reason = state.get("stop_reason")
                            elif not use_fake and tot_tok > token_cap:
                                actual_mas_status = "STOPPED_BUDGET_CEILING"
                                actual_mas_exec_mode = "STOPPED_BUDGET_CEILING"
                                mas_failure_reason = f"TokenCapExceededError: Run exceeded token cap ({tot_tok} > {token_cap})"

                            with get_session() as session:
                                mas_row = session.query(Run).filter(Run.run_id == mas_run_id).first()
                                if mas_row:
                                    mas_row.evaluation_id = eval_id
                                    mas_row.status = actual_mas_status
                                    mas_row.execution_mode = actual_mas_exec_mode
                                    mas_row.token_provenance = prov_mode
                                    mas_row.workspace_path = state["workspace_path"]
                                    mas_row.artifacts_manifest = json.dumps(mas_manifest)
                                    if mas_failure_reason and not mas_row.failure_reason:
                                        mas_row.failure_reason = mas_failure_reason
                                    if not mas_row.finished_at:
                                        mas_row.finished_at = t_end
                                else:
                                    session.add(
                                        Run(
                                            run_id=mas_run_id,
                                            task_id=t_id,
                                            evaluation_id=eval_id,
                                            system="mas",
                                            model=model,
                                            actual_model=model,
                                            execution_mode=actual_mas_exec_mode,
                                            token_provenance=prov_mode,
                                            workspace_path=state["workspace_path"],
                                            artifacts_manifest=json.dumps(mas_manifest),
                                            status=actual_mas_status,
                                            failure_reason=mas_failure_reason,
                                            started_at=t_start,
                                            finished_at=t_end,
                                        )
                                    )
                                session.commit()

                            rec = {
                                "run_id": mas_run_id,
                                "task_id": t_id,
                                "task_name": t_name,
                                "system": "mas",
                                "model": model,
                                "repeat_no": r_num,
                                "ablation": ablation,
                                "quality": q,
                                "quality_per_1k_tokens": q1k,
                                "completeness": mas_metrics["completeness"],
                                "executability": mas_metrics["executability"],
                                "consistency": mas_metrics["consistency"],
                                "consistency_method": mas_metrics.get("consistency_method", "lexical_fallback"),
                                "shared_test": mas_metrics["shared_test"],
                                "ruff": mas_metrics["ruff_violations"],
                                "bandit": mas_metrics["bandit_high"],
                                "radon": mas_metrics["radon_mi"],
                                "tokens": tot_tok,
                                "cost": mas_cost,
                                "llm_calls": totals.get("llm_calls", totals.get("call_count", 0)),
                                "wall_clock_seconds": round((t_end - t_start).total_seconds(), 2),
                                "loc": count_code_loc(state.get("workspace_path", "")),
                                "agent_breakdown": get_agent_breakdown(mas_run_id),
                                "iterations": state.get("iteration", 1),
                                "shipped_iteration": state.get("shipped_iteration", state.get("iteration", 1)),
                                "complexity": state.get("complexity"),
                                "status": actual_mas_status,
                                "execution_mode": actual_mas_exec_mode,
                                "token_provenance": prov_mode,
                                "is_live_benchmark": not use_fake,
                                "timestamp_utc": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                            }
                            if mas_failure_reason:
                                rec["error"] = mas_failure_reason
                            mas_records.append(rec)
                            all_records.append(rec)
                            _checkpoint(all_records)  # DEC-055: save each finished run at once
                            mas_q_disp = f"{q:.4f}" if q is not None else "None"
                            mas_q1k_disp = f"{q1k:.4f}" if q1k is not None else "None"
                            print(f"   [{actual_mas_status}] MAS:     Quality={mas_q_disp} | Tokens={tot_tok} | Quality/1k={mas_q1k_disp}")

                        except Exception as exc:
                            t_end = datetime.utcnow()
                            print(f"   [FAILED] MAS: Runtime exception in {mas_run_id}: {exc}")
                            totals = token_logger.get_run_totals(mas_run_id)
                            tot_tok = totals.get("total_tokens", 0)
                            mas_cost = 0.0 if use_fake else totals.get("estimated_cost", 0.0)

                            with get_session() as session:
                                mas_row = session.query(Run).filter(Run.run_id == mas_run_id).first()
                                if mas_row:
                                    mas_row.status = "FAILED"
                                    mas_row.finished_at = t_end
                                else:
                                    session.add(
                                        Run(
                                            run_id=mas_run_id,
                                            task_id=t_id,
                                            evaluation_id=eval_id,
                                            system="mas",
                                            model=model,
                                            actual_model=model,
                                            execution_mode=exec_mode,
                                            token_provenance=prov_mode,
                                            workspace_path=f"./eval/workspaces/{mas_run_id}",
                                            status="FAILED",
                                            started_at=t_start,
                                            finished_at=t_end,
                                        )
                                    )
                                session.commit()

                            fail_rec = {
                                "run_id": mas_run_id,
                                "task_id": t_id,
                                "task_name": t_name,
                                "system": "mas",
                                "model": model,
                                "repeat_no": r_num,
                                "ablation": ablation,
                                "quality": None,
                                "quality_per_1k_tokens": None,
                                "completeness": None,
                                "executability": None,
                                "consistency": None,
                                "shared_test": None,
                                "ruff": None,
                                "bandit": None,
                                "radon": None,
                                "tokens": tot_tok,
                                "cost": mas_cost,
                                "status": "FAILED",
                                "execution_mode": exec_mode,
                                "token_provenance": prov_mode,
                                "is_live_benchmark": not use_fake,
                                "timestamp_utc": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                                "error": str(exc),
                            }
                            mas_records.append(fail_rec)
                            all_records.append(fail_rec)
                            _checkpoint(all_records)  # DEC-055: save each finished run at once

                # 2. Run ChatDev
                if "chatdev" in systems:
                    cd_key = (t_id, "chatdev", r_num, ablation)
                    if resume and cd_key in completed_keys:
                        print(f"   [SKIPPED] ChatDev: Task {t_id} repeat {r_num} (ablation={ablation}) already has official row on resume.")
                    else:
                        cd_run_id = resolve_attempt_run_id(prefix, "cd", t_id, r_num, start_attempt=attempt)
                        t_start = datetime.utcnow()
                        skip_cd = False
                        if not use_fake:
                            stats = governor.get_ledger_stats()
                            if stats.get("remaining_internal_attempts", 0) < 12:
                                print(f"   [GOVERNOR HALT] Insufficient remaining daily transmissions for ChatDev ({stats.get('remaining_internal_attempts', 0)} < 12). Skipping ChatDev run.")
                                skip_cd = True

                        if skip_cd:
                            rec = {
                                "run_id": cd_run_id,
                                "task_id": t_id,
                                "task_name": t_name,
                                "system": "chatdev",
                                "model": model,
                                "repeat_no": r_num,
                                "ablation": ablation,
                                "quality": None,
                                "quality_per_1k_tokens": None,
                                "completeness": None,
                                "executability": None,
                                "consistency": None,
                                "shared_test": None,
                                "ruff": None,
                                "bandit": None,
                                "radon": None,
                                "tokens": 0,
                                "cost": 0.0,
                                "status": "STOPPED_BUDGET_CEILING",
                                "execution_mode": exec_mode,
                                "token_provenance": prov_mode,
                                "is_live_benchmark": not use_fake,
                                "timestamp_utc": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                                "error": "Governor quota ceiling threshold reached before ChatDev dispatch",
                            }
                            cd_records.append(rec)
                            all_records.append(rec)
                            _checkpoint(all_records)  # DEC-055: save each finished run at once
                            print(f"   [SKIPPED] ChatDev: Halted by transmission governor")
                        else:
                            try:
                                cd_adapter = ChatDevAdapter(llm=llm, proxy_url="http://127.0.0.1:8089/v1")
                                cd_out = cd_adapter.run_task(
                                    task=cd_task,
                                    output_base_dir=WORKSPACE_BASE,
                                    model=model,
                                    run_id=cd_run_id,
                                    use_fake=use_fake,
                                )
                                t_end = datetime.utcnow()

                                cd_metrics = self.evaluator.evaluate_project(
                                    workspace_path=cd_out["workspace_dir"],
                                    requirement=req,
                                    task_id=t_id,
                                    run_id=cd_run_id,
                                )
                                totals = token_logger.get_run_totals(cd_run_id)
                                tot_tok = totals["total_tokens"]
                                q = cd_metrics["quality"]
                                q1k = round(q / (tot_tok / 1000), 4) if (q is not None and tot_tok and tot_tok > 0) else None
                                cd_manifest = generate_artifacts_manifest(cd_out["workspace_dir"])
                                cd_cost = 0.0 if use_fake else totals["estimated_cost"]

                                cd_status = cd_out.get("status")
                                actual_cd_status = run_status
                                actual_cd_exec_mode = exec_mode
                                cd_failure_reason = cd_out.get("failed_reason") or cd_out.get("stop_reason")

                                main_py_exists = os.path.exists(os.path.join(cd_out["workspace_dir"], "main.py"))

                                if cd_status in ("FAILED", "INCOMPLETE", "STOPPED_BUDGET_CEILING", "STOPPED_PROVIDER_QUOTA", "FAILED_INFRASTRUCTURE", "TIMEOUT"):
                                    actual_cd_status = cd_status
                                    actual_cd_exec_mode = cd_status
                                elif not main_py_exists:
                                    actual_cd_status = "INCOMPLETE"
                                    actual_cd_exec_mode = "INCOMPLETE"
                                    cd_failure_reason = "Missing required artifact: main.py was not produced."
                                elif not use_fake and tot_tok > token_cap:
                                    actual_cd_status = "STOPPED_BUDGET_CEILING"
                                    actual_cd_exec_mode = "STOPPED_BUDGET_CEILING"
                                    cd_failure_reason = f"TokenCapExceededError: Run exceeded token cap ({tot_tok} > {token_cap})"
                                elif not use_fake and tot_tok == 0:
                                    actual_cd_status = "FAILED"
                                    cd_failure_reason = "INFRA_ERROR: ChatDev made zero proxy requests (bypassed proxy or failed to connect)"
                                else:
                                    actual_cd_status = run_status
                                    actual_cd_exec_mode = exec_mode

                                with get_session() as session:
                                    cd_row = session.query(Run).filter(Run.run_id == cd_run_id).first()
                                    if cd_row:
                                        cd_row.evaluation_id = eval_id
                                        cd_row.status = actual_cd_status
                                        cd_row.execution_mode = actual_cd_exec_mode
                                        cd_row.token_provenance = prov_mode
                                        cd_row.workspace_path = cd_out["workspace_dir"]
                                        cd_row.artifacts_manifest = json.dumps(cd_manifest)
                                        if cd_failure_reason:
                                            cd_row.failure_reason = cd_failure_reason
                                        if not cd_row.finished_at:
                                            cd_row.finished_at = t_end
                                    else:
                                        session.add(
                                            Run(
                                                run_id=cd_run_id,
                                                task_id=t_id,
                                                evaluation_id=eval_id,
                                                system="chatdev",
                                                model=model,
                                                actual_model=model,
                                                execution_mode=actual_cd_exec_mode,
                                                token_provenance=prov_mode,
                                                workspace_path=cd_out["workspace_dir"],
                                                artifacts_manifest=json.dumps(cd_manifest),
                                                status=actual_cd_status,
                                                failure_reason=cd_failure_reason,
                                                started_at=t_start,
                                                finished_at=t_end,
                                            )
                                        )
                                    session.commit()

                                is_cd_success = actual_cd_status in ("COMPLETED", "COMPLETED_QUALITY_GATE")
                                rec = {
                                    "run_id": cd_run_id,
                                    "task_id": t_id,
                                    "task_name": t_name,
                                    "system": "chatdev",
                                    "model": model,
                                    "repeat_no": r_num,
                                    "ablation": ablation,
                                    "quality": q if is_cd_success else None,
                                    "quality_per_1k_tokens": q1k if is_cd_success else None,
                                    "completeness": cd_metrics["completeness"] if is_cd_success else None,
                                    "executability": cd_metrics["executability"] if is_cd_success else None,
                                    "consistency": cd_metrics["consistency"] if is_cd_success else None,
                                    "consistency_method": cd_metrics.get("consistency_method", "lexical_fallback"),
                                    "shared_test": cd_metrics["shared_test"] if is_cd_success else None,
                                    "ruff": cd_metrics["ruff_violations"] if is_cd_success else None,
                                    "bandit": cd_metrics["bandit_high"] if is_cd_success else None,
                                    "radon": cd_metrics["radon_mi"] if is_cd_success else None,
                                    "tokens": tot_tok,
                                    "cost": cd_cost,
                                    "llm_calls": totals.get("llm_calls", totals.get("call_count", 0)),
                                    "wall_clock_seconds": round((t_end - t_start).total_seconds(), 2),
                                    "loc": count_code_loc(cd_out.get("workspace_dir", "")) if is_cd_success else 0,
                                    "agent_breakdown": get_agent_breakdown(cd_run_id),
                                    "status": actual_cd_status,
                                    "execution_mode": actual_cd_exec_mode,
                                    "token_provenance": prov_mode,
                                    "is_live_benchmark": not use_fake,
                                    "timestamp_utc": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                                }
                                if cd_failure_reason:
                                    rec["error"] = cd_failure_reason
                                cd_records.append(rec)
                                all_records.append(rec)
                                _checkpoint(all_records)  # DEC-055: save each finished run at once
                                cd_q_disp = f"{q:.4f}" if q is not None else "None"
                                cd_q1k_disp = f"{q1k:.4f}" if q1k is not None else "None"
                                print(f"   [{actual_cd_status}] ChatDev: Quality={cd_q_disp} | Tokens={tot_tok} | Quality/1k={cd_q1k_disp}")

                            except Exception as exc:
                                t_end = datetime.utcnow()
                                print(f"   [FAILED] ChatDev: Runtime exception in {cd_run_id}: {exc}")
                                totals = token_logger.get_run_totals(cd_run_id)
                                tot_tok = totals.get("total_tokens", 0)
                                cd_cost = 0.0 if use_fake else totals.get("estimated_cost", 0.0)

                                with get_session() as session:
                                    cd_row = session.query(Run).filter(Run.run_id == cd_run_id).first()
                                    if cd_row:
                                        cd_row.status = "FAILED"
                                        cd_row.finished_at = t_end
                                    else:
                                        session.add(
                                            Run(
                                                run_id=cd_run_id,
                                                task_id=t_id,
                                                evaluation_id=eval_id,
                                                system="chatdev",
                                                model=model,
                                                actual_model=model,
                                                execution_mode=exec_mode,
                                                token_provenance=prov_mode,
                                                workspace_path=f"./eval/workspaces/{cd_run_id}",
                                                status="FAILED",
                                                started_at=t_start,
                                                finished_at=t_end,
                                            )
                                        )
                                    session.commit()

                                fail_rec = {
                                    "run_id": cd_run_id,
                                    "task_id": t_id,
                                    "task_name": t_name,
                                    "system": "chatdev",
                                    "model": model,
                                    "repeat_no": r_num,
                                    "ablation": ablation,
                                    "quality": None,
                                    "quality_per_1k_tokens": None,
                                    "completeness": None,
                                    "executability": None,
                                    "consistency": None,
                                    "shared_test": None,
                                    "ruff": None,
                                    "bandit": None,
                                    "radon": None,
                                    "tokens": tot_tok,
                                    "cost": cd_cost,
                                    "status": "FAILED",
                                    "execution_mode": exec_mode,
                                    "token_provenance": prov_mode,
                                    "is_live_benchmark": not use_fake,
                                    "timestamp_utc": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                                    "error": str(exc),
                                }
                                cd_records.append(fail_rec)
                                all_records.append(fail_rec)
                                _checkpoint(all_records)  # DEC-055: save each finished run at once

                # 3. Run single-agent baseline (1 LLM call per task)
                if "single" in systems:
                    sa_key = (t_id, "single", r_num, ablation)
                    if resume and sa_key in completed_keys:
                        print(f"   [SKIPPED] SINGLE: Task {t_id} repeat {r_num} already has official row on resume.")
                    else:
                        sa_run_id = resolve_attempt_run_id(prefix, "single", t_id, r_num, start_attempt=attempt)
                        rec = self._run_single_agent(
                            llm=llm, req=req, t_id=t_id, t_name=t_name, model=model, r_num=r_num,
                            ablation=ablation, run_id=sa_run_id, eval_id=eval_id, use_fake=use_fake,
                            token_cap=token_cap,
                        )
                        sa_records.append(rec)
                        all_records.append(rec)
                        _checkpoint(all_records)  # DEC-055: save each finished run at once

                # 4. iCoder-style baseline (DEC-056; our reimplementation of iCoder from its paper)
                if "icoder" in systems:
                    ic_key = (t_id, "icoder", r_num, ablation)
                    if resume and ic_key in completed_keys:
                        print(f"   [SKIPPED] ICODER: Task {t_id} repeat {r_num} already has official row on resume.")
                    else:
                        ic_run_id = resolve_attempt_run_id(prefix, "icoder", t_id, r_num, start_attempt=attempt)
                        rec = self._run_single_agent(
                            llm=llm, req=req, t_id=t_id, t_name=t_name, model=model, r_num=r_num,
                            ablation=ablation, run_id=ic_run_id, eval_id=eval_id, use_fake=use_fake,
                            token_cap=token_cap, system="icoder",
                        )
                        ic_records.append(rec)
                        all_records.append(rec)
                        _checkpoint(all_records)  # DEC-055: save each finished run at once

        # Tag provider on every record so reports can separate official (gemini) runs
        try:
            from eval.provider_config import resolve_provider_settings
            _ptype = "fake" if use_fake else resolve_provider_settings().provider_type
        except Exception:
            _ptype = "fake" if use_fake else "unknown"
        for _rec in all_records:
            _rec.setdefault("provider", _ptype)
            _rec.setdefault("series", series)

        # Export CSV & Stats report & Update persistent manifest
        manifest = update_benchmark_manifest(all_records)
        export_results_csv(manifest.get("runs", []), self.results_path)
        generate_stats_markdown_report(
            [r for r in manifest.get("runs", []) if r.get("system") == "mas"],
            [r for r in manifest.get("runs", []) if r.get("system") == "chatdev"],
        )

        # Summary calculations
        mas_valid_q = [r["quality"] for r in mas_records if r.get("quality") is not None]
        cd_valid_q = [r["quality"] for r in cd_records if r.get("quality") is not None]
        mas_avg_q = sum(mas_valid_q) / len(mas_valid_q) if mas_valid_q else 0.0
        cd_avg_q = sum(cd_valid_q) / len(cd_valid_q) if cd_valid_q else 0.0
        mas_avg_tok = sum(r["tokens"] for r in mas_records) / len(mas_records) if mas_records else 0.0
        cd_avg_tok = sum(r["tokens"] for r in cd_records) / len(cd_records) if cd_records else 0.0

        sa_valid_q = [r["quality"] for r in sa_records if r.get("quality") is not None]
        sa_avg_q = sum(sa_valid_q) / len(sa_valid_q) if sa_valid_q else 0.0
        sa_avg_tok = sum(r["tokens"] for r in sa_records) / len(sa_records) if sa_records else 0.0

        def _line(label, records, valid_q, avg_q, avg_tok):
            # DEC-046: never print 0.0000 (or a -100% delta) for a system with no scored run.
            if not records:
                return
            n_infra = sum(1 for r in records if r.get("quality") is None)
            if not valid_q:
                print(f"{label}n/a (0 of {len(records)} runs scored; {n_infra} infrastructure failures, rerun with --resume)")
            else:
                note = f", {n_infra} infra failures to rerun" if n_infra else ""
                print(f"{label}{avg_q:.4f}  over {len(valid_q)} runs (Tokens/run: {avg_tok:,.1f}{note})")

        print("\n" + "=" * 70)
        print("EMPIRICAL BENCHMARK BATCH COMPLETE — SUMMARY (this batch only; dashboard has all official runs)")
        print("=" * 70)
        _line("MAS Quality:         ", mas_records, mas_valid_q, mas_avg_q, mas_avg_tok)
        _line("ChatDev Quality:     ", cd_records, cd_valid_q, cd_avg_q, cd_avg_tok)
        _line("Single-agent Quality:", sa_records, sa_valid_q, sa_avg_q, sa_avg_tok)
        ic_valid_q = [r["quality"] for r in ic_records if r.get("quality") is not None]
        _line("iCoder-style Quality:", ic_records, ic_valid_q,
              sum(ic_valid_q) / len(ic_valid_q) if ic_valid_q else 0.0,
              sum(r["tokens"] for r in ic_records) / len(ic_records) if ic_records else 0.0)
        print(f"Manifest Updated:    {MANIFEST_FILE} (Completed Paired Repeats: {manifest['summary']['completed_paired_repeats']})")
        print("-" * 70)
        if cd_valid_q and mas_valid_q and cd_avg_q > 0:
            gain_vs_cd = ((mas_avg_q - cd_avg_q) / cd_avg_q) * 100
            print(f"MAS Quality Difference vs ChatDev (same model and tasks): {gain_vs_cd:+.1f}%")
        if sa_valid_q and mas_valid_q and sa_avg_q > 0:
            gain_vs_sa = ((mas_avg_q - sa_avg_q) / sa_avg_q) * 100
            print(f"MAS Quality Difference vs Single-agent (same model and tasks): {gain_vs_sa:+.1f}%")
        from eval.published_references import PUBLISHED_REFERENCES
        _ref = PUBLISHED_REFERENCES["gpt-4o"]
        print(
            f"Published iCoder (GPT-4o, different 20 tasks; indicative only, NOT a local result): "
            f"Quality={_ref['icoder_quality']:.4f}, Tokens/task={_ref['icoder_tokens_per_task']:,.0f}"
        )
        print("=" * 70 + "\n")

        return {
            "evaluation_id": eval_id,
            "tasks_count": len(tasks),
            "mas_quality": mas_avg_q,
            "chatdev_quality": cd_avg_q,
            "mas_tokens_per_task": mas_avg_tok,
            "chatdev_tokens_per_task": cd_avg_tok,
            "single_quality": sa_avg_q,
            "single_tokens_per_task": sa_avg_tok,
            "icoder_reference_quality": 0.7924,
            "icoder_reference_tokens": 104883.2,
            "manifest_summary": manifest["summary"],
        }


def _assert_safe_live_config(model: str, allow_openrouter: bool = False) -> None:
    """Aborts with a clear error if provider settings are unsafe for a live/benchmark run.

    Called before every live API dispatch. Never makes network calls.
    """
    from eval.provider_config import resolve_provider_settings, validate_for_live_run

    settings = resolve_provider_settings()
    # Allow the model arg to override BENCH_MODEL for the check
    if model and model != "fake":
        import os as _os
        env_copy = dict(_os.environ)
        env_copy["BENCH_MODEL"] = model
        from eval.provider_config import resolve_provider_settings as _rps
        settings = _rps(env_copy)

    ok, msgs = validate_for_live_run(settings, allow_openrouter=allow_openrouter)
    if not ok:
        fail_msgs = [m for m in msgs if m.startswith("[FAIL]")]
        print("\n[SAFETY ABORT] Live run refused — provider configuration is unsafe:")
        for m in fail_msgs:
            print(f"  {m}")
        print("Fix your .env configuration then re-run --preflight.")
        sys.exit(1)
    # Print any warnings non-fatally
    for m in msgs:
        if m.startswith("[WARN]"):
            print(m)


def _run_smoke(tasks_file: Optional[str], model: str, systems: List[str], allow_openrouter: bool = False) -> None:
    """Runs exactly the first task of the tasks file with both systems, 1 repeat, live.

    Prints a summary of requests used, tokens used, the exact model name reported by the
    provider response, and the local ledger count.
    THIS FUNCTION MAKES LIVE API CALLS. The maintainer must invoke it explicitly via --smoke.
    """
    _assert_safe_live_config(model, allow_openrouter=allow_openrouter)

    target_file = tasks_file or "eval/tasks_v2.json"
    runner = EvaluationRunner()
    tasks = runner.load_tasks(tasks_file=target_file)
    if not tasks:
        print("[SMOKE] No tasks found in tasks file — aborting.")
        sys.exit(1)

    first_task = tasks[0]
    print(f"\n{'=' * 70}")
    print(f"SMOKE TEST — Task: {first_task.get('task_id')} | {first_task.get('name', '')}")
    print(f"Model: {model}  |  Systems: {', '.join(systems)}")
    print(f"{'=' * 70}\n")

    result = runner.run_benchmark(
        task_count=1,
        repeats=1,
        repeat_no=1,
        task_id=first_task["task_id"],
        model=model,
        use_fake=False,
        systems=systems,
        attempt=None,
        require_embeddings=False,
        resume=False,
        stop_at_budget=True,
        tasks_file=target_file,
        ablation="A0",
    )

    # Print smoke summary
    print(f"\n{'=' * 70}")
    print("SMOKE TEST SUMMARY")
    print(f"{'=' * 70}")
    for sys_name in systems:
        sys_key = f"{sys_name}_tokens_per_task"
        toks = result.get(sys_key, "N/A")
        print(f"  {sys_name.upper()}: tokens={toks}")
    try:
        from mas.core.governor import global_governor as governor
        stats = governor.get_ledger_stats()
        ledger_count = stats.get("today_internal_count", "N/A")
        print(f"  Ledger requests today: {ledger_count}")
    except Exception:
        print("  Ledger count: (unavailable)")
    print(f"{'=' * 70}\n")


def reset_environment():
    """Wipes all existing database records and workspace folders clean."""
    import shutil
    from mas.db.session import get_engine, init_db
    from mas.db.models import Base

    print("Cleaning database...")
    eng = get_engine()
    Base.metadata.drop_all(bind=eng)
    Base.metadata.create_all(bind=eng)

    print("Cleaning workspaces...")
    for ws_dir in ["./workspace", WORKSPACE_BASE]:
        if os.path.exists(ws_dir):
            for item in os.listdir(ws_dir):
                item_path = os.path.join(ws_dir, item)
                if os.path.isdir(item_path):
                    shutil.rmtree(item_path, ignore_errors=True)
                elif not item.startswith("."):
                    try:
                        os.remove(item_path)
                    except Exception:
                        pass
    print("Environment reset complete.")


def main():
    parser = argparse.ArgumentParser(description="MAS Evaluation Runner")
    parser.add_argument("--dry-run", action="store_true", help="Print dry run plan (0 model calls)")
    parser.add_argument("--pilot", action="store_true", help="Run 1-task pilot for MAS and ChatDev")
    parser.add_argument("--benchmark", action="store_true", help="Run benchmark across MAS and ChatDev")
    parser.add_argument("--reset", action="store_true", help="Wipe all existing database data and workspaces clean")
    parser.add_argument("--task-id", "--task", dest="task_id", type=str, default=None, help="Target a specific canonical task ID (e.g. srdd_educ_01)")
    parser.add_argument("--systems", "--system", dest="systems", type=str, default="mas,chatdev", help="Comma-separated systems to evaluate: mas,chatdev, or 'all'")
    parser.add_argument("--model", type=str, default="fake", help="Model condition (e.g. 'fake', 'cohere/north-mini-code:free', 'openai/gpt-4o')")
    parser.add_argument("--tasks", type=int, default=20, help="Number of benchmark tasks to run if task-id is omitted")
    parser.add_argument("--repeats", type=int, default=1, help="Repetitions per task")
    parser.add_argument("--repeat-no", type=int, default=1, help="Starting repeat number for execution")
    parser.add_argument("--attempt", type=int, default=None, help="Explicit attempt number override")
    parser.add_argument("--live", action="store_true", help="Explicitly declare live API execution mode")
    parser.add_argument("--require-embeddings", action="store_true", help="Abort before any live run if the embedding model cannot load.")
    parser.add_argument("--resume", action="store_true", help="Resume benchmark, skipping tasks with existing official rows")
    parser.add_argument("--stop-at-budget", action="store_true", help="Stop cleanly before exhausting daily quota")
    parser.add_argument("--estimate", action="store_true", help="Estimate requests, tokens, daily limits, and days needed")
    parser.add_argument("--preflight", action="store_true", help="Run offline preflight verification checklist")
    parser.add_argument("--tasks-file", type=str, default=None, help="Tasks JSON specification file")
    parser.add_argument("--ablation", type=str, default="A0", choices=["A0", "A1", "A2", "A3", "A4"], help="Ablation condition (A0..A4)")
    parser.add_argument("--smoke", action="store_true", help="Smoke test: run the first task with both systems, 1 repeat, live — prints token/request summary")
    parser.add_argument("--allow-openrouter", action="store_true", help="Allow OpenRouter as benchmark provider (results labeled provider=openrouter and excluded from official tables)")
    args = parser.parse_args()

    if args.reset:
        reset_environment()

    runner = EvaluationRunner()

    if args.preflight:
        success = runner.run_preflight(allow_openrouter=getattr(args, "allow_openrouter", False))
        sys.exit(0 if success else 1)

    if args.estimate:
        runner.run_estimate(tasks_file=args.tasks_file, task_count=args.tasks, repeats=args.repeats)
        return

    raw_systems = args.systems.strip().lower()
    if raw_systems in ("all", "both"):
        systems_list = ["mas", "chatdev"]
    else:
        systems_list = [s.strip().lower() for s in raw_systems.split(",") if s.strip()]

    use_fake = (args.model == "fake" and not args.live)

    # Safety guard: reject dangerous config before any live/benchmark run
    if (args.benchmark or args.task_id or getattr(args, "smoke", False)) and not use_fake:
        _assert_safe_live_config(args.model, allow_openrouter=getattr(args, "allow_openrouter", False))

    if getattr(args, "smoke", False):
        _run_smoke(
            tasks_file=args.tasks_file,
            model=args.model,
            systems=systems_list,
            allow_openrouter=getattr(args, "allow_openrouter", False),
        )
        return

    if args.dry_run:
        runner.print_dry_run()
    elif args.pilot:
        runner.run_pilot(model=args.model, use_fake=use_fake)
    elif args.benchmark or args.task_id:
        runner.run_benchmark(
            task_count=args.tasks,
            repeats=args.repeats,
            repeat_no=args.repeat_no,
            task_id=args.task_id,
            model=args.model,
            use_fake=use_fake,
            systems=systems_list,
            attempt=args.attempt,
            require_embeddings=args.require_embeddings,
            resume=args.resume,
            stop_at_budget=args.stop_at_budget,
            tasks_file=args.tasks_file,
            ablation=args.ablation,
        )
    else:
        runner.print_dry_run()


if __name__ == "__main__":
    main()



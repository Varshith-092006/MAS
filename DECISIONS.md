# Architecture and Design Decisions (DECISIONS.md)

This document tracks architectural decisions, source precedence, specification conflicts, chosen defaults, model configurations, evaluation constraints, and security policies for **MAS (Multi-Agent Software Engineering Team)**.

---

### Record: Provider Config Safety, Precedence, and OpenRouter Exclusion

- **ID**: DEC-013
- **Date**: 2026-11-10
- **Decision**: Google Gemini API is the sole authorized provider for official benchmark results. OpenRouter is explicitly excluded. A new module `eval/provider_config.py` enforces this.
- **Context & Reason**:
  - The previous `.env.example` and preflight were OpenRouter-centric, letting an OpenRouter key pass the key check and OpenRouter model IDs (e.g. `google/gemini-3.5-flash-lite` with the owner prefix) pass the model check. This made it possible to run the benchmark on the wrong provider without any error.
  - The free-tier constraint (AGENTS.md) pins the provider to **Google AI Studio** (aistudio.google.com) because:
    1. OpenRouter imposes a free-tier daily cap of ~50 requests on its proxy layer, far below the Gemini free tier's 500/day.
    2. OpenRouter results cannot be reproduced independently (the router may change which model serves a request), violating the benchmark reproducibility requirement.
    3. The Gemini API provides a direct, deterministic, rate-limited endpoint that is stable across days.
  - Safety rules added in `eval/provider_config.py` and `eval/runner.py`:
    1. `PROVIDER_*` vars take precedence over `OPENROUTER_*` when any `PROVIDER_*` var is non-empty.
    2. Live/benchmark runs refuse to start if `BENCH_MODEL` is empty, `openrouter/free`, or a placeholder.
    3. Provider type is detected from `PROVIDER_BASE_URL` host only.
    4. For the Gemini provider: the key must start with `AIza`; a `sk-or-` key is immediately rejected; the `google/` model prefix is a warning that is normalized away.
    5. For the OpenRouter provider: benchmark runs are blocked unless `--allow-openrouter` is passed (in which case results rows are labeled `provider=openrouter` and excluded from official tables).
    6. `scripts/list_models.py` now prints `Provider: <type> (<host>)` at the top.
    7. `scripts/make_report.py` checks that all official rows share the same provider and model and aborts if they differ, naming the conflicting values.
- **Impact**: Running `--preflight` or `--benchmark --live` with an OpenRouter key on the Gemini URL (or vice versa) now produces a clear `[FAIL]` error before any quota is spent.
- **Evaluator frozen**: eval/neutral_evaluator.py unchanged.

---

### Record: Source Precedence and Input Limitation

- **ID**: DEC-001
- **Date**: 2026-10-06
- **Decision**: Precedence hierarchy and input limitation handling.
- **Source**: System instructions and Workspace inventory.
- **Context & Reason**:
  - Expected primary document: `MAS_Documentation_v3.md`.
  - Directory search confirmed `MAS_Documentation_v3.md` is **missing** from the workspace.
  - Workspace contains `Documentation for Building.pdf` ("MAS Multi-Agent Software Engineering Team 7-Day MVP Research Documentation — Revised", 7 pages), `LLD.pdf` (Low Level Design, 42 pages), `HLD.pdf` (High Level Design, 19 pages), and `iCoder` research paper.
  - **Input Limitation Recorded**: In accordance with system instructions ("if MAS_Documentation_v3.md is missing, report that as an input limitation before proceeding"), `Documentation for Building.pdf` is adopted as the primary revised specification of truth, followed by `LLD.pdf` (Priority 2 for classes, algorithms, schema, APIs) and `HLD.pdf` (Priority 3 for system boundaries and architecture).
- **Impact**: All specifications adhere strictly to `Documentation for Building.pdf` and `LLD.pdf`.

---

### Record: Deterministic Complexity Router Rules and Thresholds

- **ID**: DEC-002
- **Date**: 2026-10-06
- **Decision**: Zero LLM calls in Router; score 0–3 is `SIMPLE`, score 4+ is `STRUCTURED`.
- **Source**: `Documentation for Building.pdf` (Doc 2, Sec 5), `LLD.pdf` (Sec 7.1).
- **Context & Reason**:
  - The Router must not call any language model.
  - Regex rules detect:
    1. Persistence / database
    2. Authentication / login / accounts
    3. Multiple roles / permissions
    4. External integrations / APIs / HTTP
    5. Analytics / metrics / reporting
    6. Workflow / state machine
  - Structural separators: `,`, ` and `, `;`, bullet points (`•`, `-`, `*`, `\d+\.`).
    - Count $\ge 7 \implies +2$
    - Count $\ge 4 \implies +1$
  - Requirement length: word count $> 80 \implies +1$.
- **Impact**: Fast, zero-token routing between simple single-shot developer flow and structured architect-driven flow.

---

### Record: Inter-Agent Artifact Contracts and JSON Schema Validation

- **ID**: DEC-003
- **Date**: 2026-10-06
- **Decision**: Canonical Pydantic models with exported JSON Schemas for 7 core artifacts.
- **Source**: `Documentation for Building.pdf` (Doc 2, Sec 4), `LLD.pdf` (Sec 7.5).
- **Context & Reason**:
  - Required artifacts: `TaskPlan`, `UserStory`, `Architecture`, `CodePatch`, `ReviewReport`, `TestReport`, `ReflectionDecision`.
  - Pydantic models are canonical. JSON Schema is exported and checked at runtime.
  - On validation error:
    1. Producer agent is retried once with validation error feedback.
    2. If retry fails: rollback workspace to last valid Git checkpoint.
    3. Rerun producer from rolled-back state.
    4. If still invalid: fail the run with reason `ARTIFACT_INVALID`.
- **Impact**: Malformed artifacts are never passed downstream; all validation errors, retries, and rollbacks are recorded in append-only events.

---

### Record: Database Schema and Scope Separation

- **ID**: DEC-004
- **Date**: 2026-10-06
- **Decision**: 9 tables according to LLD Section 4.2; strict separation between `neutral` and `internal` metrics.
- **Source**: `LLD.pdf` (Sec 4.2, 4.4), `Documentation for Building.pdf` (Doc 2, Sec 10).
- **Context & Reason**:
  - Tables: `tasks`, `evaluations`, `runs`, `agent_events`, `artifacts`, `checkpoints`, `model_calls`, `metrics`, `config_snapshots`.
  - `agent_events` is append-only.
  - `metrics` has a `scope` column:
    - `neutral`: metrics for direct cross-system comparison with ChatDev (Completeness, Executability, Consistency, Quality, Shared test, Ruff, Bandit, Radon).
    - `internal`: MAS diagnostic metrics (MAS pytest pass rate, pytest coverage, adaptive score).
  - Explicitly excluded: `users`, `roles`, `audit_logs`, JWT authentication.
  - Supports SQLite for lightweight local testing and PostgreSQL for production Docker deployment.
- **Impact**: Zero contamination of cross-system comparison from MAS internal diagnostics.

---

### Record: LLM Provider, Logging Proxy, and Token Measurement

- **ID**: DEC-005
- **Date**: 2026-10-06
- **Decision**: Single `LLMProvider` interface; measured tokens derived solely from provider API usage fields.
- **Source**: `Documentation for Building.pdf` (Doc 2, Sec 12, Doc 3, Sec 5), `LLD.pdf` (Sec 3.2.9).
- **Context & Reason**:
  - `LLMProvider.generate(...)` implemented by `OpenAIProvider` and `FakeLLMProvider`.
  - All calls (MAS and ChatDev) go through a local logging proxy.
  - Proxy and provider record: `input_tokens`, `output_tokens`, `total_tokens`, `latency_ms`, `request_id`, `estimated_cost`.
  - Under no circumstances are token counts derived from character length or local tokenizers.
  - Per-run engineering token cap: 60,000 tokens. If exceeded, run is marked `FAILED` with `TOKEN_CAP_EXCEEDED` and preserved in results.
- **Impact**: Strict experimental validity and reproducible token auditing.

---

### Record: Adaptive Stopping Policy

- **ID**: DEC-006
- **Date**: 2026-10-06
- **Decision**: Stopping rule uses internal MAS signals only; neutral evaluator is never imported or called.
- **Source**: `Documentation for Building.pdf` (Doc 2, Sec 8), `LLD.pdf` (Sec 7.4).
- **Context & Reason**:
  - Formula:
    $CE_t = 0.5 \times (\text{Completeness}_t + \text{Executability}_t)$
    $S_t = 0.30 \times \text{InternalTest}_t + 0.10 \times \text{Ruff}_t + 0.15 \times \text{Bandit}_t + 0.10 \times \text{Radon}_t + 0.15 \times \text{Reviewer}_t + 0.20 \times CE_t$
    $\Delta_t = S_t - S_{t-1}$
  - Defaults: $\text{STOP\_EPSILON} = 0.02$, $\text{PATIENCE} = 2$, $\text{MAX\_ITERATIONS} = 3$.
  - Stop conditions:
    1. Clean result (no critical defects and internal tests pass).
    2. Marginal gain $\Delta_t < 0.02$ for 2 consecutive iterations.
    3. Reached maximum iterations (3).
- **Impact**: Token efficiency without premature termination on broken code.

---

### Record: Docker Sandbox Design and Isolated Execution

- **ID**: DEC-007
- **Date**: 2026-10-06
- **Decision**: Disposable container execution with `--network none`, 512 MB RAM, 1 CPU, 64 PIDs, read-only base image, writable `/workspace` mount only, and 30–60s execution timeout.
- **Source**: `Documentation for Building.pdf` (Doc 3, Sec 3), `LLD.pdf` (Sec 8.4).
- **Context & Reason**:
  - Host safety prevents generated code from making external network calls, modifying host systems, or installing arbitrary packages during evaluation.
  - Disposable container ensures isolated state.
  - Local subprocess sandbox fallback with clean environment and strict timeouts is provided for environments without active Docker daemons.
- **Impact**: Total host environment protection and reproducible sandbox execution.

---

### Record: AST Structural Review vs LLM Semantic Review Separation

- **ID**: DEC-008
- **Date**: 2026-10-06
- **Decision**: Deterministic Python `ast` module performs all structural analysis; GPT-4o-mini is restricted strictly to semantic review.
- **Source**: `Documentation for Building.pdf` (Doc 2, Sec 6), `LLD.pdf` (Sec 7.2).
- **Context & Reason**:
  - LLMs are unreliable and token-expensive at computing graph cycles, resolving local modules, and finding reverse dependencies.
  - ASTAnalyzer builds directed dependency graph, runs 3-color DFS cycle detection, resolves local modules, identifies unresolved imports, and calculates transitive reverse-dependency impact sets with 0 tokens.
  - GPT-4o-mini performs only requirement-to-code semantic alignment.
- **Impact**: Substantial token cost savings and 100% deterministic structural cycle detection.

---

### Record: Context Slicing Policy

- **ID**: DEC-009
- **Date**: 2026-10-06
- **Decision**: Iteration 1 sends planned files; subsequent iterations send only $\text{changed\_files} \cup \text{AST impact set}$, plus sliced UML.
- **Source**: `LLD.pdf` (Sec 7.3).
- **Context & Reason**:
  - Resending the entire codebase every round causes quadratic token growth as repository size expands.
  - ContextSlicer isolates only directly modified files and modules that depend transitively on those modifications.
- **Impact**: Keeps prompt token overhead minimal across iterative development rounds.

---

### Record: Isolation of Neutral Evaluator

- **ID**: DEC-010
- **Date**: 2026-10-06
- **Decision**: Neutral evaluator is situated entirely in `eval/` outside `mas/` package, and is never called during MAS runtime loops.
- **Source**: `Documentation for Building.pdf` (Doc 2, Sec 7), `LLD.pdf` (Sec 7.7).
- **Context & Reason**:
  - Prevents target metric leakage into agent prompt optimizations.
  - Evaluates both MAS and ChatDev outputs identically using:
    - Completeness
    - Executability
    - Consistency (`all-MiniLM-L6-v2`)
    - Shared Fixed Test (Level 1 + Level 2 checks)
    - Ruff, Bandit, Radon
- **Impact**: Unbiased empirical benchmarking and scientific validity.

---

### Record: SRDD Task Set Selection Policy

- **ID**: DEC-011
- **Date**: 2026-10-06
- **Decision**: Fixed seed 42 selects exactly 4 tasks per category across Education, Work, Life, Games, and Creation (20 tasks total).
- **Source**: `Documentation for Building.pdf` (Doc 2, Sec 13, Doc 5, Sec 1).
- **Context & Reason**:
  - The 20 tasks are saved to `eval/tasks.json` and persisted in the database `tasks` table once, remaining fixed for all benchmark runs.
- **Impact**: Consistent task baseline for all 3 repeats across MAS and ChatDev.

---

### Record: Pinned ChatDev Commit

- **ID**: DEC-012
- **Date**: 2026-10-06
- **Decision**: Pinned ChatDev commit `836f32e6584c3600f6c268a719c8f0f074d0ef9b` (v1.0.0 release).
- **Source**: System instructions and `Documentation for Building.pdf`.
- **Context & Reason**:
  - Eliminates variability caused by ongoing commits in ChatDev main branch.
  - Routes OpenAI API base URL to MAS local logging proxy to capture provider-reported token usage identically.
- **Impact**: Controlled, reproducible comparison against the primary baseline.

---

### Record: Core Benchmark Experiment Matrix & Planning Token Envelope

- **ID**: DEC-013
- **Date**: 2026-10-06
- **Decision**: 300 core model runs total (120 Main GPT-4o, 60 Cheaper MAS GPT-4o-mini, 120 Ablations A1–A6 on GPT-4o-mini). A0 is reference row from existing MAS repeats.
- **Source**: `Documentation for Building.pdf` (Doc 2, Sec 13, Doc 5).
- **Context & Reason**:
  - Engineering planning token envelope is 8.4M tokens (4.8M + 1.2M + 2.4M).
  - Explicitly labeled as an *engineering planning envelope*, not measured benchmark data.
  - `--dry-run` prints the matrix and token envelope with 0 model calls.
- **Impact**: Predictable token resource budgeting and clear ablation boundaries.

---

### Record: Statistical Methodology

- **ID**: DEC-014
- **Date**: 2026-10-06
- **Decision**: Two-sided paired permutation test ($\alpha = 0.05$, 10,000 trials) on task-level paired means across 3 repeats.
- **Source**: `Documentation for Building.pdf` (Doc 2, Sec 13), `LLD.pdf` (Sec 7.8).
- **Context & Reason**:
  - Non-parametric permutation test avoids distributional assumptions for code generation metrics.
  - Primary metrics: Quality and Quality per 1,000 tokens.
  - Reports: mean $\pm$ SD, median, Cohen's $d$, 95% confidence interval, and two-sided $p$-value.
- **Impact**: Rigorous statistical inference for academic publication standards.

---

### Record: Requirement Change Request and Obsolete Code Handling

- **ID**: DEC-015
- **Date**: 2026-10-06
- **Decision**: Change request flow computes requirement diff, finds seed modules, computes AST transitive impact set, updates only affected files, runs regression tests, and flags obsolete code.
- **Source**: `LLD.pdf` (Sec 6.3, 7.6).
- **Context & Reason**:
  - Eliminates full project rewriting on specification changes.
  - Preserves regression test verification and tracks unused functions.
- **Impact**: High token efficiency and backward compatibility during iterative requirements evolution.

---

### Record: Single-Route React Frontend Architecture

- **ID**: DEC-016
- **Date**: 2026-10-06
- **Decision**: Single route `/runs/:runId` built with React + Tailwind CSS, containing RunHeader, StatusBanner, AgentLog, MetricsTable, and TokenCostChart.
- **Source**: `Documentation for Building.pdf` (Doc 4, Sec 3-4).
- **Context & Reason**:
  - Excludes complex administrative dashboards or authentication pages.
  - Connects to REST API and WebSocket for live event streaming.
- **Impact**: Minimalist, high-performance UI tailored specifically for run inspection.

---

### Record: Canonical Task Identity Reconciliation & Diagnostic Pilot Status

- **ID**: DEC-017
- **Date**: 2026-10-11
- **Decision**: Canonical task `srdd_educ_01` is strictly anchored to `eval/tasks.json` as "Science Question Solver" (Requirement: *"Step-by-step science question solver providing explanations and solutions."*, SHA-256: `15b83bd79330fcf4a79de4ad9cbc725ffeba2a695f1b76bf4d1ca567c4740012`). The previous live pilot runs (`mas_srdd_educ_01_live` and `cd_srdd_educ_01_live`) are marked as `DIAGNOSTIC_RUN` due to dataset-integrity unalignment (they executed the non-canonical QuickStudy prompt) and are retained solely for audit history.
- **Source**: Fairness gate pre-benchmark audit.
- **Context & Reason**:
  - The string `"eval/tasks.json"` was accidentally passed as the `seed` argument to `load_srdd_benchmark_tasks()`, sampling row 716 (`QuickStudy`) instead of canonical row 606 (`Science Question Solver`, seed 42).
  - Canonical dataset is preserved intact; old reports are reconciled.
- **Impact**: Strict task identity integrity and byte-for-byte identical requirement dispatch across systems.

---

### Record: Unified Benchmark Software-Generation Contract

- **ID**: DEC-018
- **Date**: 2026-10-11
- **Decision**: Both MAS and ChatDev must adhere to a single unified software-generation contract (`BENCHMARK_TASK_CONTRACT.md`): Python 3.11+ executable artifacts with a standard entry point (`main.py`), Python standard library / bundled dependencies, and strict execution sandbox bounds (1 CPU, 512MB RAM, 45s timeout).
- **Source**: iCoder comparative protocol (*IST*, 2026).
- **Context & Reason**:
  - Eliminates language mismatch (MAS generating HTML/JS vs. ChatDev generating Python Tkinter).
  - Enforces identical expectations across both systems without special-case scoring exceptions.
- **Impact**: Standardized output expectations for fair, symmetrical benchmark execution.

---

### Record: Symmetric Neutral Evaluation & Fixed Behavioral Testing

- **ID**: DEC-019
- **Date**: 2026-10-11
- **Decision**: All candidate systems are evaluated using external, frozen neutral tests (`eval/checks/test_srdd_educ_01.py` and `NeutralEvaluator`). Smoke tests must exercise actual module imports, object instantiation, domain solving logic, and clean lifecycle termination, rather than passing solely by bypassing UI mainloop stubs.
- **Source**: Evaluator symmetry audit.
- **Context & Reason**:
  - ChatDev previously received $E=1.0$ because `tk.Tk.mainloop` was stubbed out without verifying domain functionality, while MAS received $E=0.0$ because only `.py` files were inspected.
  - Frozen primary metric $Q_i = C_i \times E_i \times S_i$ remains unchanged.
  - Level 2 neutral tests verify actual physics, chemistry, and biology queries before awarding passing marks.
- **Impact**: Rigorous, symmetric behavioral verification preventing superficial smoke passes.

---

### Record: Strict Model Routing Enforcement & Fallback Prohibition for Research Integrity

- **ID**: DEC-020
- **Date**: 2026-10-11
- **Decision**: Strict model condition enforcement and explicit prohibition of provider fallbacks for all benchmark runs. If a run or agent requests `openai/gpt-4o`, `openai/gpt-4o-mini`, or `openai/gpt-3.5-turbo`, the upstream provider response must be strictly verified against the requested condition (`is_model_match`). Upstream payloads explicitly disable fallbacks (`"provider": {"allow_fallbacks": false}`). If a mismatched model is returned or model metadata is omitted, `ModelMismatchError` is raised, the run is flagged as `MODEL_MISMATCH_DIAGNOSTIC`, and it is strictly quarantined and excluded from all valid empirical research aggregates. Usage-based cost is derived strictly from the verified actual serving model's pricing catalog (or marked `None` / unavailable if uncataloged), never fabricated from the requested model.
- **Source**: MAS Critical Model-Routing Audit.
- **Context & Reason**:
  - Audit of historical runs revealed that `ReviewerAgent` had a hardcoded default to `openrouter/free`, which OpenRouter routed to free models (`liquid/lfm-2.5-2.6b:free`, `cohere/north-mini-code:free`). This contaminated the run-level label when `actual_model` was overwritten with the reviewer's model.
  - Previous claims of a matched GPT-4o comparison were therefore invalid.
  - Historical records are preserved in `mas.db` for complete auditability with status `MODEL_MISMATCH_DIAGNOSTIC` or `DIAGNOSTIC_RUN`, but excluded from comparative benchmark aggregates.
  - `model_calls` table is updated with `requested_model`, `actual_model`, `request_id`, and secret-redacted `raw_metadata` columns.
- **Impact**: Zero silent model substitution, guaranteed parity between requested and evaluated conditions, auditable model metadata, and honest provenance tracking.

---

### Record: Explicit Model Allowlist & Rejection of Variant Prefixes

- **ID**: DEC-021
- **Date**: 2026-10-11
- **Decision**: Replaced permissive family-prefix model matching in `is_model_match()` with an explicit allowlist mapping canonical requested models directly to their verified, documented dated snapshots (`VERIFIED_MODEL_SNAPSHOTS`).
- **Source**: Final Model Identity Verification Audit.
- **Context & Reason**:
  - Permissive string prefix matching (`r_canon.startswith(...)`) risked accepting unauthorized variants such as audio (`gpt-4o-audio-preview`), realtime (`gpt-4o-realtime-preview`), search-preview (`gpt-4o-search-preview`), instruct (`gpt-3.5-turbo-instruct`), or free-tier substitutions.
  - Strict allowlist explicitly bounds `openai/gpt-4o` to `{"openai/gpt-4o", "openai/gpt-4o-2024-05-13", "openai/gpt-4o-2024-08-06", "openai/gpt-4o-2024-11-20"}`.
  - `openai/gpt-4o-mini` is explicitly bounded to `{"openai/gpt-4o-mini", "openai/gpt-4o-mini-2024-07-18"}`.
  - `openai/gpt-3.5-turbo` is bounded to documented snapshots (`0125`, `1106`, `0613`, `16k`) and strictly excludes `-instruct`.
  - Missing or unverified model identity triggers immediate `ModelMismatchError`.
- **Impact**: Absolute identity certainty for LLM calls across all agents, preventing subtle variant substitution or pricing distortions.

---

### Record: Canonical Workspace Confirmation and Local Development Authorization

- **ID**: DEC-022
- **Date**: 2026-10-17
- **Decision**: Final workspace authorization for local development on desktop host `VARSHITH` at `C:\Users\The Mighty King\Desktop\Final Year Project`. Cross-machine transfer to external host `lenovo` is formally superseded and no longer required.
- **Source**: User Phase 2C explicit authorization.
- **Context & Reason**:
  - The legacy codebase, datasets (`data_attribute_format.csv`, `eval/tasks.json`), research PDFs (`Documentation for Building.pdf`, `HLD.pdf`, `LLD.pdf`, `iCoder_...pdf`), database run histories (`mas.db`), and 77-test offline test suite all physically reside and are fully verified on `C:\Users\The Mighty King\Desktop\Final Year Project`.
  - The workspace status transitions from `BLOCKED_PENDING_LEGACY_TRANSFER_VERIFICATION` to `AUTHORIZED_LOCAL_DEVELOPMENT`.
  - Development proceeds directly within the verified canonical repository without greenfield replacement or Git history reset.
- **Impact**: Unblocks Phase 2C to focus directly on agent quality, collaboration, and objective performance optimization using verified free OpenRouter models.

---

### Record: Level 1 Evaluator Protocol Versioning (v1.3) & CLI Multi-Invocation Smoke Verification

- **ID**: DEC-023
- **Date**: 2026-10-17
- **Decision**: Enhanced Level 1 entry-point smoke protocol from Evaluator `v1.2` to `v1.3`. When an application's entry point exits with standard argument usage requirements (e.g. `argparse` code 2 with usage notice), the smoke check verifies startup via `--help` (exit code 0) and controlled temporary file fixtures. Clean usage error exits from incomplete invocations are no longer mislabeled as functional breakage ($E=0$). True negatives (syntax errors, import failures, unhandled exceptions) strictly preserve $E=0$. The legacy methodology is preserved under `v1.2` and `calculate_executability_v1_2` to prevent silent drift or historical score invalidation. Level 2 behavioral suite pass rate remains the primary domain correctness metric.
- **Source**: Phase 2F Evaluator Validation Audit.
- **Context & Reason**:
  - In Phase 2E, the CSV Sales CLI achieved 100% (4/4) on Level 2 behavioral tests, but was assigned $E=0$ by Level 1 smoke because zero-argument invocation triggered `argparse`'s required file argument error.
  - Zero-argument invocation cannot distinguish a working CLI from broken code unless `--help` and valid inputs are exercised.
  - Symmetrical protocol applies identically to any future CLI or script candidate.
- **Impact**: Eliminates false executability rejections for argument-driven tools while preventing premature declaration of full domain correctness from `--help` alone.

---

### Record: Adaptive Stopping Quality Gate Distinction & Review Grounding

- **ID**: DEC-024
- **Date**: 2026-10-17
- **Decision**: Explicitly bifurcated multi-agent loop stopping status into `COMPLETED_QUALITY_GATE` and `STOPPED_MAX_ITERATIONS_WITH_OPEN_FINDINGS`. Reaching `max_iterations` alone never implies successful quality validation. Reflection stopping policy strictly enforces that executed behavioral tests outweigh self-assessment, and positive marginal score gain ($\Delta > 0$) cannot hide open critical findings. Reviewer findings claiming syntax errors, missing entry points, or missing stdout are cross-checked against deterministic AST parsers and execution logs; unsupported findings are tagged as dispositioned false positives rather than driving false revision cycles.
- **Source**: Phase 2F Defect Closure & Quality Gate Verification.
- **Context & Reason**:
  - In Phase 2E, run `mas_dev_csv_sales_1792211689` reached 3 iterations with 2 open critical findings reported by the Reviewer, yet was stamped `COMPLETED`.
  - Reviewer findings claiming syntax errors were false positives triggered by zero-argument smoke failures.
  - Honest research accounting demands clear distinction between runs that passed quality validation and runs bounded by iteration ceilings with unresolved findings.
- **Impact**: Complete transparency in audit history, preventing artificial inflation of system success rates.

---

### Record: Phase 2G Multi-Task Development Pilot Series & Daily Budget Ceilings

- **ID**: DEC-025
- **Date**: 2026-10-17
- **Decision**: Established a bounded 4-run multi-task development pilot series (`dev_markdown_toc_01` [SIMPLE], `dev_inventory_system_01` [STRUCTURED, invoking real ArchitectAgent], `dev_log_analyzer_01` [Data-Processing], and `dev_markdown_toc_01_repeat` [Repeat for consistency assessment]) completely outside the locked benchmark dataset (`eval/tasks.json`). Explicitly defined conservative ceilings: max 15 logical calls per run, max 60,000 provider-reported tokens per run, max 45 outbound HTTP transmissions per UTC day, and strict zero-cost enforcement on `cohere/north-mini-code:free` (`allow_fallbacks=False`). When OpenRouter returns HTTP 429 (`limit_source: openrouter_free_tier_daily`, `free-models-per-day`), runs checkpoint safely as `STOPPED_BUDGET_CEILING` without tight retry loops or silent paid model substitution.
- **Source**: Phase 2G Multi-Task Pilot Series & Generalization Specification.
- **Context & Reason**:
  - Confirmatory benchmark dataset must remain locked and pristine; multi-agent generalization must be proven on independent development tasks first.
  - Free tier quota limits must be strictly respected; exhausting daily limits must stop execution safely rather than falling back to unverified models or paid keys.
- **Impact**: Total cost containment ($0.00), deterministic quota governance, and absolute separation of development tuning from confirmatory evaluation.

---

### Record: Non-Masking of Upstream Infrastructure and Quota Errors in Agent Artifact Production Loop

- **ID**: DEC-026
- **Date**: 2026-10-17
- **Decision**: Updated `BaseAgent.produce_valid_artifact` to immediately propagate upstream infrastructure, quota, and rate-limit exceptions (`OpenRouterAPIError`, `ModelMismatchError`, `TokenCapExceededError`, `DispatchCeilingExceededError`, `DailyTransmissionsCeilingExceededError`) rather than catching them as candidate dictionary exceptions and triggering 3 futile retry/rollback loops. Infrastructure errors now bubble directly to the orchestrator workflow to halt and checkpoint runs safely with the true root cause recorded.
- **Source**: Phase 2G Error Handling & Quota Preservation Audit.
- **Context & Reason**:
  - Previously, when an HTTP 429 rate limit error occurred, `candidate = {"__producer_exception__": str(e)}` caused the validator to fail for missing artifact fields, prompting the agent to retry generation twice more, spamming the rate-limited provider and masking a quota error into a schema validation failure.
  - Distinguishing upstream provider errors from downstream artifact schema non-conformance prevents wasted model calls and guarantees honest telemetry.
- **Impact**: Eliminates futile retry loops on HTTP 429/quota limits, preserves provider goodwill, and records accurate failure causes in the run database.

---

### Record: Provider Quota Governor, Reconciled Accounting Ledger, and Exact Terminal State Taxonomy

- **ID**: DEC-027
- **Date**: 2026-10-17
- **Decision**: Implemented `ProviderQuotaGovernor` in `mas/core/governor.py` and integrated it with `MASWorkflow` and `OpenRouterProvider` to enforce:
  1. Reconciled provider quota checking via non-intrusive `/api/v1/auth/key` endpoint without consuming generation tokens.
  2. Global stop on the first daily-quota HTTP 429 (`limit_source: openrouter_free_tier_daily`, `free-models-per-day`) or when provider reports 0 remaining requests, immediately halting remaining tasks in the pilot series for that UTC day.
  3. Strict internal cap of 45 outbound HTTP transmissions per UTC day, counting every outbound attempt (successful calls, failed requests, and diagnostic probes).
  4. Exact terminal state taxonomy:
     - `COMPLETED_QUALITY_GATE`: all independent behavioral tests pass, no open critical findings, all evidence present.
     - `STOPPED_MAX_ITERATIONS_WITH_OPEN_FINDINGS`: iteration or marginal gain limit reached with unresolved issues.
     - `STOPPED_BUDGET_CEILING`: internal call dispatch (15) or token (60,000) ceiling reached.
     - `STOPPED_PROVIDER_QUOTA`: upstream provider free-model daily quota unavailable (`remaining: 0`).
     - `FAILED_INFRASTRUCTURE`: genuine network, connection, or server (5xx) infrastructure failure.
     - `FAILED_QUALITY_GATE`: generated software failed acceptance criteria or Level 2 behavioral suite.
- **Source**: Phase 2H Quota Reconciliation & Controlled Live Pilot Specification.
- **Impact**: Zero wasted generation tokens, 100% accurate attribution of provider errors, and safe automated pause until provider daily reset (00:00:00 UTC).

---

### Record: Unified Outbound Transmission Ledger, Scratch Script Isolation, and Resumption Governor Enforcement

- **ID**: DEC-028
- **Date**: 2026-10-17
- **Decision**: 
  1. Established an authoritative persistent outbound transmission ledger in `eval/outbound_transmission_ledger.json` that records every outbound HTTP request (generation calls, retry transmissions, 429 probe attempts, `/api/v1/auth/key` metadata queries, and scratch diagnostics).
  2. Permanently recorded the historical 2026-10-17 internal transmission cap breach (54 outbound attempts vs. 45 ceiling, excess = 9) without retroactive reclassification.
  3. Wrapped and secured all standalone diagnostic scripts in `scratch/` with `ProviderQuotaGovernor` dispatch permission checks, preventing unmonitored requests.
  4. Enforced counter reset strictly at 00:00:00 UTC, counting the single required preflight metadata query as 1 HTTP transmission against the new day's 45-request ceiling (leaving 44 available).
  5. Mandated strict paused state while upstream free-model quota remains exhausted (`free_model_daily_requests.remaining == 0`) and reset time has not arrived.
- **Source**: Phase 2J Safe Post-Reset Resumption and Live Development Pilot Completion Mandate.
- **Context & Reason**:
  - Transparent research integrity requires recording cap breaches openly rather than silently excluding diagnostic or failed requests.
  - Diagnostic scripts operating independently of the workflow caused unmetered traffic that contributed to provider rate-limit exhaustion.
  - Ensuring the counter resets only on a true UTC day boundary and counting metadata checks guarantees compliance with the 45-transmission budget.
- **Impact**: Zero unmetered outbound requests, persistent historical auditability, and deterministic adherence to provider reset boundaries.

---

### Record: Instrumented HTTP Client Wrapper (GovernedHTTPClient), Universal Outbound Transmission Accounting, and Quota Reset Resumption Protocol

- **ID**: DEC-029
- **Date**: 2026-10-17
- **Decision**:
  1. Built and integrated `GovernedHTTPClient` in `mas/core/governor.py`, a shared instrumented transport/client wrapper routing every outbound HTTP request across the repository.
  2. Enforced that EVERY outbound transmission (completion generation, schema retries, network retries, HTTP 429 attempts, key-metadata requests, and diagnostic calls) increments the persistent ledger counter exactly once.
  3. Pre-transmission cap enforcement: before any request transmits bytes over the wire, `GovernedHTTPClient` evaluates the daily transmission ceiling; if exhausted, `DailyTransmissionsCeilingExceededError` rejects the request before transmission.
  4. Failed network transmissions (e.g. `ConnectError`, `TimeoutException`) and HTTP 429/5xx responses are recorded in the ledger with their diagnostic status and exceptions without double counting in error handlers.
  5. Closed all direct HTTP client bypasses across `scratch/` (`test_or.py`, `check_catalog.py`, `verify_openrouter_auth.py`, `diagnose_reasoning.py`, `test_dev_token_budget.py`, `test_dev_effort_low.py`, `test_live_codepatch.py`).
  6. Added 8 comprehensive offline unit tests (`tests/test_transmission_governor_audit.py`) proving all governance invariants without live network calls.
  7. Test suite isolated from the production ledger via `MAS_LEDGER_PATH` in `tests/conftest.py`, ensuring offline testing never pollutes production audit records.
  8. Preserved the historical 2026-10-17 cap breach (54 transmissions / 45 cap) and maintained strictly paused live generation while current UTC time precedes the 00:00:00 UTC daily reset boundary.
- **Source**: Phase 2K Verified Quota Reset, Transmission Governance, and Live Pilot Resumption Mandate.
- **Context & Reason**:
  - Independent diagnostic scripts and schema retry paths could potentially bypass high-level workflow checks if not governed at the HTTP client layer.
  - A universal instrumented wrapper guarantees 100% accounting fidelity: every single TCP/HTTP transmission is persistently accounted for before or at transmission time.
- **Impact**: Absolute transmission governance coverage, full offline regression suite expanded to 140 passing tests, and deterministic quota safety across all development pilots.

---

### Record: Race-Safe Interprocess Governance, Atomic Two-Phase Transmission Reservations, Crash Consistency, and Controlled Pilot Resumption Protocol

- **ID**: DEC-030
- **Date**: 2026-10-17
- **Decision**:
  1. **Interprocess Concurrency Safety (`InterprocessLedgerLock`)**: Implemented platform-aware cross-process advisory file locking (`msvcrt.locking` on Windows, `fcntl.flock` on POSIX) targeting `eval/outbound_transmission_ledger.json.lock`. Multiple processes sharing the ledger cannot oversubscribe or race the daily transmission cap.
  2. **Two-Phase Reservation State Machine**:
     - Phase 1 (`reserve_transmission`): Atomically verifies remaining daily budget under the cap, increments `total_outbound_http_transmissions` by exactly 1, writes a persistent attempt record in state `RESERVED` to disk, and returns a unique `attempt_id`. If cap reached, raises `DailyTransmissionsCeilingExceededError` before any wire transport.
     - Phase 2 (`finalize_transmission`): Upon transport completion, updates the attempt record with HTTP status or network exception (`SUCCEEDED`, `HTTP_ERROR`, `NETWORK_ERROR`). Invariant: finalization is strictly idempotent and NEVER increments `total_outbound_http_transmissions`.
  3. **Crash Consistency**: Ledger persistence utilizes atomic temporary write, `flush()`, `os.fsync()`, and `os.replace()`. Any unfinalized `RESERVED` attempt remains counted against the daily allowance across crashes or restarts.
  4. **Universal Bypass Closure**: Closed all raw `httpx`/`requests` entry points across `mas/core/proxy.py`, `scripts/test_models.py`, and all diagnostic scripts under `scratch/`.
  5. **11 Offline Governance Verification Tests**: Built comprehensive offline verification suite in `tests/test_transmission_governor_audit.py` (concurrency stress, cap rejection before transport, reservation persistence, crash recovery, idempotency, retry allocation, failed attempt accounting, multi-governor oversubscription, UTC date rollover, bypass closure, and test ledger isolation).
  6. **Strict Network Restriction Enforcement**: Enforced mandatory pause prior to `2026-10-18 00:00:00 UTC` with 0 calls to OpenRouter (no auth/key, catalog, or generation). Preserved historical 2026-10-17 ledger record (54 transmissions / 45 cap).
- **Source**: Phase 2L Race-Safe Transmission Governance and Controlled Live Pilot Resumption Mandate.
- **Context & Reason**:
  - Outbound accounting must be robust against concurrent worker processes and sudden process termination or unhandled exceptions after network dispatch.
  - Pre-dispatch reservation ensures that even if a network timeout or crash occurs mid-flight, the transmission allowance is already accurately accounted for.
- **Impact**: Zero cap races, crash-resilient accounting, 143 passed offline regression tests, and ironclad adherence to daily transmission limits.

---

### Record: Programmatic Reset Boundary Verification, Strict Pre-Reset Network Freeze, and Controlled Post-Reset Live Pilot Protocol

- **ID**: DEC-031
- **Date**: 2026-10-17
- **Decision**:
  1. **Programmatic Reset Boundary Enforcement**: Mandated that all pilot execution checks the system UTC timestamp programmatically against `2026-10-18 00:00:00 UTC` at startup. If the boundary has not passed, execution stops immediately with zero outbound OpenRouter requests (no `/api/v1/auth/key` queries, model catalog queries, diagnostic probes, or generation dispatches).
  2. **No Unverified Auto-Resumption**: Clarified that automated polling or phantom resumption must not be assumed without a dedicated scheduler/persistent daemon. All pilot tasks remain checkpointed in `STOPPED_PROVIDER_QUOTA` and require human-initiated or scheduled re-execution post-reset.
  3. **Post-Reset Single-Preflight Gate**: Once UTC time >= `2026-10-18 00:00:00 UTC`, the coordinator performs exactly ONE governed `/api/v1/auth/key` preflight, accounted as Transmission 1 of 45 in the new day's ledger. A non-positive or ambiguous quota response halts the run immediately with no retries.
  4. **Strict Architectural Sequencing**: Task B (`dev_inventory_system_01`) requires concrete database and event evidence that `ArchitectAgent` generates the architecture before developer generation begins.
  5. **Independent Level 2 Quality Gates**: Only mark tasks `COMPLETED_QUALITY_GATE` upon passing all independent Level 2 behavioral assertions without open critical reviewer findings.
- **Source**: Phase 2M Post-Reset Live Pilot Execution and Quality Validation Mandate.
- **Context & Reason**:
  - Outbound quota calls prior to the documented reset boundary waste daily allowances and violate provider constraints.
  - Transparent research requires explicit programmatic boundary gates and verifiable offline artifacts.
- **Impact**: Zero network leakage, persistent audit preservation, deterministic boundary adherence, and strict quality verification.
- **Supersession Note (Phase 2O Reconciliation)**: The endpoint reference to `/api/v1/auth/key` in item 3 above is explicitly superseded by **DEC-032** for all active implementation purposes, which establishes OpenRouter's documented `GET https://openrouter.ai/api/v1/key` endpoint. The historical text of DEC-031 is preserved unmodified for audit trail fidelity.

---

### Record: Preflight Endpoint Audit, Fail-Closed Quota Parsing, and Model Availability Decoupling

- **ID**: DEC-032
- **Date**: 2026-10-17
- **Supersedes**: Supersedes the deprecated `/api/v1/auth/key` endpoint references in **DEC-031** (item 3) for all active implementation purposes.
- **Decision**:
  1. **Documented Endpoint Correction**: Reconciled active quota-check implementation and preflight inspection in `mas/core/llm.py` (`OpenRouterProvider.check_key_metadata`) and `mas/core/governor.py` (`ProviderQuotaGovernor.check_upstream_key_status`) to query OpenRouter's documented key information endpoint `GET https://openrouter.ai/api/v1/key` (replacing deprecated `/api/v1/auth/key`).
  2. **Fail-Closed Quota Parsing**: Replaced permissive defaulting with strict validation of `data.free_model_daily_requests.remaining`. Execution halts safely (`can_proceed=False`, `is_quota_exhausted=True`) on zero quota (`remaining <= 0`), missing `free_model_daily_requests` object, missing or non-numeric `remaining` field, malformed/non-dict JSON responses, or authentication/HTTP errors. Unknown quota is never silently treated as available.
  3. **Decoupled Model Availability**: Do not claim the key-information endpoint confirms model availability. Retain configured inference model fixed at `cohere/north-mini-code:free` with `allow_fallbacks: False`. Validate served-model identity (`is_model_match`), availability, and $0.00 cost strictly on the first generation response. If model mismatch occurs, raise `ModelMismatchError` and halt cleanly without switching models.
  4. **Exact-Once Transmission Accounting**: Ensure exactly one internal HTTP transmission is reserved and finalized for one actual preflight transmission (Transmission 1/45 on a fresh UTC day), with no automated retries and no duplicate metadata requests during task dispatches (`provider=None`).
  5. **Historical Ledger Immutability**: Preserved the historical 2026-10-17 ledger record unchanged at 54 transmissions (45 ceiling, 9 excess) without altering past endpoint strings.
- **Source**: Phase 2N Final Preflight Endpoint Audit Mandate.
- **Context & Reason**:
  - The OpenRouter documentation specifies `GET /api/v1/key` for key metadata and rate limit inspection.
  - Speculative quota calculations (e.g. `limit - used` fallback) risked silent execution during ambiguous upstream states.
  - Transparent research requires verifiable served-model identity rather than inferring availability from key tokens.
- **Impact**: 148/148 passed regression tests, zero unverified network dispatches, robust fail-closed quota gating, and verified readiness for Task A.

---

### Record: Phase 0 Baseline Test Status and Governance Audit

- **ID**: DEC-033
- **Date**: 2026-11-09
- **Decision**: Established pre-change baseline verification, ChatDev submodule pin audit, and AGENTS.md governance contract.
- **Source**: Free-tier benchmark realignment mandate.
- **Baseline test status**:
  - Full test suite execution: `python -m pytest tests/ -q`
  - Results: **224 passed in 29.20s**, 0 failed, 0 errors.
  - Baseline failing or erroring tests: None.
  - Submodule audit:
    - `git -C external/ChatDev log -1 --format=%H`: `c1c31e28864df6b8b0394683b8286436ce41b5ce` (matches pinned base commit)
    - `git -C external/ChatDev status --short`: clean (no local edits in tracked files)
- **Impact**: Baseline integrity confirmed. Ready to execute Phase 1.

---

### Record: Phase 1 Validity Fixes and Discrepancy Audit

- **ID**: DEC-034
- **Date**: 2026-11-09
- **Decision**:
  1. **Problem A (Generic Prompts)**: Purged all task-specific hardcoded keywords (`ScienceQuestionSolver`, `photosynthesis`, `atomic numbers`, `speed/velocity`, `Multi-Domain Requirements`) from `mas/agents/developer.py`. Retained strictly generic Python engineering instructions.
  2. **Problem B (Symmetric CLI Contract)**: Created shared `CLI_CONTRACT_SUFFIX` in `eval/task_text.py` and wrapped requirement formulation via `get_augmented_requirement()`. Both MAS and ChatDev now receive byte-for-byte identical requirement text appending the CLI contract. Removed hardcoded `--help`/0-arguments hints from MAS Developer prompts so no asymmetrical information advantage exists.
  3. **Problem C (Reliable Consistency & Embedder Limits)**:
     - Updated `pyproject.toml` dependencies with `numpy`, `sentence-transformers`, `tiktoken`, `ruff`, `bandit`, `radon`, `scipy`, and `pyyaml`.
     - Added `consistency_method` (`embedding` vs `lexical_fallback`) tracking across scorers, `NeutralEvaluator`, `results.csv`, and reports.
     - Enforced `eval.consistency_max_code_chars` (default 2000) in `config.yaml` and `eval/scorers/icoder_metrics.py` to prevent OOM/divergence on large codebases while preserving deliberate configuration.
     - Added `--require-embeddings` flag in `eval/runner.py` CLI to abort before live runs if sentence-transformers is unavailable.
  4. **Problem D (Score Audit via `scripts/audit_scores.py`)**:
     - Audited all 32 runs in `results.csv` against on-disk workspaces.
     - Found 30 workspaces intact, 2 workspaces absent (pre-workspace aborts).
     - Verified that all completed live runs matched stored scores within 0.01. Exactly 1 discrepancy was identified (`sim_cd_srdd_educ_01_r1_attempt2`, where metrics were stored as None in CSV for a simulation run despite valid generated files). No data was rewritten.
- **Source**: Phase 1 Validity & Benchmark Integrity Mandate.
- **Impact**: 231/231 passing regression tests, strict parity between systems, and verifiable consistency metrics.

---

### Record: Phase 2 Free-Tier Multi-Day Benchmark Architecture

- **ID**: DEC-035
- **Date**: 2026-11-09
- **Decision**:
  1. **Provider-Agnostic Client**: Added `PROVIDER_BASE_URL`, `PROVIDER_API_KEY`, and `BENCH_MODEL` environment settings across `mas/core/llm.py` and `mas/core/proxy.py`, falling back to `OPENROUTER_*` vars. Defaulted Gemini base URL to `https://generativelanguage.googleapis.com/v1beta/openai/`. Stripped OpenRouter-only fields (`provider.allow_fallbacks`) for non-OpenRouter providers.
  2. **Model Pinning**: Configured `__SET_BENCH_MODEL_IN_ENV__` placeholder in `config.yaml`. The runner and LLM client refuse to start live generation without `BENCH_MODEL` set. Handled optional `models/` prefix gracefully in `is_model_match`.
  3. **Configurable Daily Budget Governor & Sliding Window Rate Limiter**:
     - Configured `provider.daily_request_limit: 500`, `requests_per_minute: 12`, `tokens_per_minute: 200000`, `safety_margin: 0.10` (effective daily cap: 450 requests), `quota_timezone: "America/Los_Angeles"` in `config.yaml`.
     - Built `SlidingWindowRateLimiter` enforcing both RPM (12) and TPM (200k) with a sliding 60-second window, preventing 429 errors.
     - Rolled over ledger at local midnight of `provider.quota_timezone` rather than UTC.
     - Updated `tests/test_provider_quota_governor.py` assertion to dynamically check `governor.internal_daily_cap - 1` reflecting the configured cap.
  4. **Multi-Day Resumability**: Added `--resume` and `--stop-at-budget` flags to `eval/runner.py`. `--resume` reads manifest to skip official runs while re-running `INTERRUPTED` runs from scratch. `--stop-at-budget` exits cleanly before daily quota breach.
  5. **Failure Classification**: Implemented `classify_failure()` categorizing runs into `INFRA_ERROR` (retried up to twice) or `QUALITY_FAILURE` (Quality = 0 in official results).
  6. **Estimator**: Added `python -m eval.runner --estimate` projecting 18 pairs/day and 2 days for 20 tasks under the 450 effective daily request cap.
  7. **Scripts**: Created `scripts/list_models.py` to inspect available provider model IDs securely without disclosing keys.
- **Source**: Phase 2 Free-Tier Benchmark Alignment Mandate.
- **Impact**: 239/239 passing unit and regression tests, zero unverified live calls, and safe multi-day execution capability.

---

### Record: Phase 4 Quality Improvement and Call Reduction (Generic Only)

- **ID**: DEC-037
- **Date**: 2026-11-09
- **Decision**:
  1. **Unified Token Cap (100,000 tokens)**:
     - Unified `limits.max_tokens_per_run: 100000` in `config.yaml`.
     - Removed hardcoded 60,000 token defaults from `mas/core/llm.py`, `mas/core/governor.py`, and `eval/runner.py`.
     - Parameterized token boundary test suites (`test_phase2aa_budget_and_chatdev.py`, `test_phase2y_token_budget_and_evidence.py`) to dynamically test against `token_logger.max_tokens_per_run`.
  2. **Delimiter Blocks Format for Developer**:
     - Switched Developer code generation prompt to structured delimiter blocks (`=== FILE: <filename> ===\n<code>\n=== END FILE ===`) with robust parsing handling markdown preambles, missing end markers, and raw code text without escaping errors. Maintained JSON parsing as backward-compatible fallback.
  3. **Deterministic Repair & Smoke Check (`mas/analysis/deterministic_checker.py`)**:
     - Implemented `DeterministicRepairChecker.run_checks` inspecting code for missing `main.py`, AST syntax errors, stub implementations (`NotImplementedError`, lone `pass`, ellipsis `...`), and smoke execution crashes.
     - Added targeted repair loop in `DeveloperAgent.targeted_repair` to fix deterministic issues without spending a full multi-agent iteration.
  4. **Skip Reviewer on Clean Execution**:
     - In `mas/core/workflow.py`, when deterministic checks pass, smoke run passes, and internal tests pass with zero failures, skipped calling the Reviewer LLM. Emits a synthetic `ReviewReport(status="PASSED", critical_issues=0)`. Saves 1 LLM call per run.
  5. **Tester Assertion Truncation**:
     - In `mas/agents/tester.py`, truncated test failure traceback and output details to at most 40 lines and max 5 test failure details to prevent prompt bloat.
  6. **Prompt Hygiene & Token Cap Management**:
     - Capped prompt lists (subtasks, architecture files, review findings, reflection items) to the latest 5 entries.
  7. **Call Tracking & Efficiency Verification**:
     - Added `llm_calls` accounting to `TokenLogger`, persisted across `results.csv` and manifest summaries.
     - On clean first-try execution, total LLM calls $\le 3$ (Manager 1, Developer 1, Tester 1).
- **Source**: Phase 4 Quality Improvement and Call Reduction Mandate.
- **Impact**: 260/260 passing unit and regression tests (9 new tests in `tests/test_phase4_quality_and_call_reduction.py`).
- **Risks**: Skipping Reviewer on clean runs could miss subtle domain logic discrepancies if internal tests are shallow; mitigated by triggering Reviewer whenever any smoke test or assertion fails.


- **ID**: DEC-036
- **Date**: 2026-11-09
- **Decision**:
  1. **New Task Selection (`scripts/select_tasks.py`)**:
     - Mapped all 40 SRDD subcategories from `data_attribute_format.csv` to the iCoder paper's 5 major categories (Education, Work, Life, Games, Creation) and wrote `eval/category_map.json`.
     - *Categorization judgments noted*: `News` mapped to `Education` (knowledge/informational reference), `Budgeting` mapped to `Work` (financial management), `Notebook` mapped to `Life` (personal notes), `Data` mapped to `Work` (analytics), `Entertainment` mapped to `Creation` (creative/multimedia).
     - Filtered candidate tasks with description lengths strictly between 40 and 80 words (724 candidates).
     - Deterministically sampled 4 tasks per major category (20 total) with random seed 42 and no duplicate names into `eval/tasks_v2.json`.
     - SHA-256 (`aa902c027cfb0a137ca220d1db03f73ce94b9d3bfd6b7da9f8bfd83b83baf5b3`) verified and recorded in `eval/benchmark_manifest.json` under `tasks_v2_sha256`. Preserved `eval/tasks.json`.
     - Added `--tasks-file` option to `eval/runner.py`.
  2. **Honest Counting & No Cherry-Picking**:
     - Designated official row per `(task_id, system, repeat_no, ablation)` as the FIRST attempt that is not an `INFRA_ERROR`.
     - `QUALITY_FAILURE` runs are officially retained and count as Quality = 0.0.
     - Only `INFRA_ERROR` runs (e.g., 429, daily quota ceiling, timeouts) may be retried.
     - Added `official` (true/false) and `retry_reason` columns to `results.csv` and `eval/benchmark_manifest.json`.
     - Simulation-only runs (`SIMULATION_ONLY`) are strictly labeled and excluded from official stats.
     - `--resume` skips tasks that already possess an official row.
  3. **Advanced Hypothesis Testing & Distribution Statistics (`eval/stats.py`)**:
     - Added `wilcoxon_signed_rank_test` using `scipy.stats.wilcoxon`, safely handling small n, identical pairs, and zero differences without crashing.
     - Added `bootstrap_ci` computing 95% percentile confidence intervals with 10,000 resamples and fixed seed 42.
     - Added `calculate_success_rate` reporting the share of official finished runs per system in `eval/reports.py`.
     - Preserved paired permutation test and Cohen's d effect size.
  4. **Ablation Matrix Implementation (A0-A4)**:
     - Implemented `--ablation` switches across `mas/core/workflow.py`, `mas/core/context.py`, `mas/agents/reviewer.py`, and `config.yaml`:
       - `A0`: Full MAS (default).
       - `A1`: No complexity router (forces ArchitectAgent execution even on SIMPLE tasks).
       - `A2`: No AST impact slicing (sends full repository file set every iteration).
       - `A3`: No evidence-grounded review (ReviewerAgent skips deterministic AST cycles, Ruff, Bandit, and Sandbox outputs).
       - `A4`: No reflection loop (forces loop termination at iteration 1).
     - Recorded `ablation` ID across all results.csv rows, Evaluation records, and manifest run entries.
- **Source**: Phase 3 Benchmark Scope, Fairness, and Ablation Architecture.
- **Impact**: 251/251 passing unit tests (12 new tests in `tests/test_phase3_tasks_stats_ablations.py`).

---

### Record: Phase 5 Fair ChatDev Baseline, Simulation Guard, and Reproducible Patch

- **ID**: DEC-038
- **Date**: 2026-11-09
- **Decision**:
  1. **ChatDev Simulation Guard**:
     - Labeled all simulated ChatDev execution runs strictly as `SIMULATION_ONLY` (`status`, `execution_mode`, `token_provenance`) in `eval/chatdev_adapter.py`.
     - Hardened `eval/reports.py` and `eval/stats.py` to exclude `SIMULATION_ONLY` and `SIMULATED` rows from all markdown tables, aggregate metric distributions, and success rate calculations.
  2. **Experimental Fairness Enforcement**:
     - Pinned logging proxy default URL to `http://127.0.0.1:8089/v1`.
     - In `mas/core/proxy.py`, enforced `temperature=0.0` and `seed=42` on every forwarded model request for both MAS and ChatDev.
     - Verified both systems receive identical requirement text augmented via `eval/task_text.py`.
  3. **Windows Subprocess Compatibility**:
     - Configured ChatDev subprocess execution with `sys.executable`, `PYTHONIOENCODING=utf-8`, `PYTHONUTF8=1`, `encoding="utf-8"`, `errors="replace"`, and 900s timeout.
  4. **Preflight Verification CLI (`python -m eval.runner --preflight`)**:
     - Implemented offline checklist inspecting: ChatDev pinned commit (`c1c31e2886`), non-empty API key, valid `BENCH_MODEL`, offline embedder/lexical status, proxy start/stop clean cycle on port 8089, and remaining governor quota (>= 15 requests).
  5. **Extended Efficiency Metrics**:
     - Added `wall_clock_seconds`, `loc` (lines of non-empty, non-comment code in `*.py` excluding tests), and `llm_calls` across `rec` dictionary and `results.csv` export for both systems.
  6. **Daily Transmission Ledger Integration**:
     - ChatDev requests routed through `mas/core/proxy.py` are counted in the daily governor ledger via `GovernedHTTPClient`. If a live run produces zero proxy tokens, the runner flags the run as `INFRA_ERROR` (`FAILED`).
  7. **Reproducible ChatDev Setup**:
     - Exported `patches/chatdev_local.patch` (SHA-256 `bf239f6157240df3ffed505e0e1f05e8c4e84f7c70006d51fc62e70d8105584b`) capturing local fixes against upstream `v1.0.0` (`5defde31792346e0cc302f672a33e766ef955dd8`).
     - Created `scripts/setup_chatdev.py` automating repository cloning, checkout, and clean patch application.
- **Source**: Phase 5 Fair Baseline and Reproducibility Mandate.
- **Impact**: 267/267 passing unit tests (7 new tests in `tests/test_phase5_chatdev_and_simulation_guard.py`).

---

### Record: Phase 6 Reporting and Run Guide

- **ID**: DEC-039
- **Date**: 2026-11-09
- **Decision**:
  1. **Unified Reporting Engine (`scripts/make_report.py`)**:
     - Built single offline reporting script reading `results.csv` or `eval/benchmark_manifest.json` and exporting Tables 1–6 in Markdown to stdout and `reports/benchmark_report.md`.
     - Exported thesis-ready LaTeX tabular tables to `reports/tables.tex` with escaped text characters and standard tabular environments.
     - Exported machine-readable summary statistics to `reports/summary.csv`.
     - Added optional matplotlib visualization generation to `reports/figures/` (quality boxplot and quality vs. tokens scatter plot) with graceful fallback when uninstalled.
     - Implemented "NOT RUN" fallback when benchmark data is absent to uphold Rule 1.
  2. **Optional Dependencies Specification (`pyproject.toml`)**:
     - Defined `report = ["matplotlib>=3.7.0", "pandas>=2.0.0"]` under `[project.optional-dependencies]` without bloating core runtime requirements.
  3. **Comprehensive Run Guide (`RUN_FINAL.md`)**:
     - Created detailed, step-by-step operator guide covering environment setup, preflight verification, multi-day execution (`--resume --stop-at-budget`), ablation runs (A1–A4), report generation, and troubleshooting (429 handling, $0.00 verification, ledger status inspection, single-task re-runs).
- **Source**: Phase 6 Reporting and Run Guide Mandate.
- **Impact**: 269/269 passing unit tests (2 new tests in `tests/test_phase6_make_report.py`).

---

### Record: Phase 7 Clean Up and Repository Hygiene

- **ID**: DEC-040
- **Date**: 2026-11-09
- **Decision**:
  1. **Archive Directory Creation & File Movement (Zero Deletions)**:
     - Established `archive/` directory preserving full git history without any file deletions.
     - Moved legacy scratch exploration scripts into `archive/scratch/`.
     - Moved historical experiment backup snapshots into `archive/backups/`.
     - Moved 22 legacy phase reports (`PHASE_2*.md`), legacy methodology documents, and transfer verification files into `archive/`. Preserved `submission/` directory intact.
  2. **README Overhaul**:
     - Modernized `README.md` to reflect the current architecture, complete repository layout, 100% offline test suite instructions (269 tests), and reference to `RUN_FINAL.md` for benchmark operations.
     - Documented free-tier Google Gemini rate limits (500 daily requests, 12 RPM, 200k TPM, Midnight Pacific rollover) and core research integrity guarantees.
- **Source**: Phase 7 Clean Up Mandate.
- **Impact**: 269/269 passing unit tests; clean, professional repository layout.








---

### Record: Phase 8 Deterministic Tester, Review-Once Policy, Single-Agent Baseline, Conformance Check, Dashboard

- **ID**: DEC-041
- **Date**: 2026-11-22
- **Decision**:
  1. **Deterministic Tester (behaviour change, intended)**: `TesterAgent` used to ask the LLM to *write* a TestReport (pass rate, coverage) from the requirement and the smoke exit code, so the numbers were model-invented and cost 1 LLM call per iteration (plus retries on JSON failures). It now builds the report from real execution with **zero LLM calls**: entry-point smoke protocol, `python main.py --help` exit code (part of the shared requirement text, so no information asymmetry), placeholder scan (pass / ... / NotImplementedError / docstring-only bodies / TODO/FIXME), and any `test_*.py` the Developer wrote, run by a dependency-free in-sandbox runner (`python:3.11-slim` has no pytest). `coverage` is 0.0 (not measured, never invented). Legacy mode stays behind `quality_improvements.deterministic_tester: false`.
  2. **Real completeness signal**: Reflection used a hardcoded `completeness: 1.0`; it now uses the Tester's measured internal completeness. The DeterministicRepairChecker uses the same placeholder scan, so the repair loop and the report agree. This is the paper's ReviewBot rule (no TODO/pass placeholders, Sec. 3.2.4), not a copy of the frozen evaluator (which is unchanged).
  3. **Review-once policy (behaviour change, intended)**: with honest test signals, the Phase 4 skip rule would have skipped semantic review on almost every run. The Reviewer now runs at least once per run and is skipped only when a previous review PASSED and the code is still clean. A clean SIMPLE run is still 3 LLM calls (Manager, Developer, Reviewer); the third call now does useful review instead of producing a TestReport. Every non-clean iteration saves 1 call (no Tester LLM). In the 394 recorded exploratory live calls, the LLM Tester was 46 of 280 MAS calls (16%) and 74,168 of 1,038,112 MAS-agent tokens (7%); that cost is gone.
  4. **Reverse-architecture conformance (new, 0 LLM calls)**: `mas/analysis/conformance.py` diffs the Architect's design (planned files, classes in the class diagram, module dependencies) with an AST model of the built code (iCoder Sec. 3.2.2 reverse validation). Deviations go to the Reviewer as evidence. STRUCTURED path only.
  5. **Single-agent baseline (`--systems single`)**: one LLM call per task, generic prompt, same augmented requirement, provider, model, temperature, seed, token logger and frozen evaluator as MAS and ChatDev. Unparseable output is a quality failure (Quality 0), never re-sent.
  6. **Runner bug fix**: `token_cap` was referenced in `run_benchmark` but never defined there, so every normally finished *live* MAS/ChatDev run would have raised NameError and been stored as FAILED. Simulation never reached that line, so tests did not catch it. Now defined from `limits.max_tokens_per_run`; regression test added.
  7. **Telemetry**: every run record now carries `agent_breakdown` (per-agent calls, input/output/total tokens, latency, summed from provider-reported `model_calls` rows), `provider`, `iterations` and `complexity`. The end-of-batch summary no longer prints "MAS vs iCoder" deltas or "token reduction vs iCoder" (different model and tasks); it prints the published numbers as indicative only.
  8. **Dashboard**: `scripts/make_dashboard.py` writes a self-contained `reports/dashboard.html` (+ `_data.json`) with three separated tiers: OFFICIAL (official, live, provider gemini), EXPLORATORY (older real calls in mas.db, labelled, never shown as results), and published references (indicative). Simulation rows are excluded. Empty tiers show NOT RUN.
  9. **Report script**: `scripts/make_report.py` forces UTF-8 stdout (fixed 2 failing tests on Windows cp1252 consoles).
- **Tests changed on purpose**: `tests/test_research_validity.py::test_25` (Tester no longer calls the LLM; Reviewer runs once), `tests/test_phase4_quality_and_call_reduction.py` (review-once test; legacy-mode skip test added; trim test pinned to `mode="llm"`).
- **Not changed**: frozen evaluator (`eval/neutral_evaluator.py`, `eval/scorers/*`, `eval/checks/*`), benchmark hashes, task files, ChatDev, HLD/LLD/PDF, frontend.
- **Impact**: 322 passed (baseline before this phase: 293 passed, 2 failed). No live model calls were made.

---

### Record: Accept the Newer Google API Key Format ("AQ.")

- **ID**: DEC-042
- **Date**: 2026-11-22
- **Decision**: The Gemini key check (`eval/provider_config.py`) accepted only keys starting with `AIza`. Google AI Studio now also issues keys in a newer format starting with `AQ.`. The maintainer's `AQ.` key failed preflight even though `scripts/list_models.py` listed models with it against the Gemini endpoint. Both prefixes are now accepted (`GOOGLE_KEY_PREFIXES`). OpenRouter `sk-or-` keys and unknown prefixes still fail. The key is never printed: only its length and prefix class are reported.
- **Amends**: DEC-013 item 4 ("the key must start with `AIza`").
- **Tests**: 2 new tests in `tests/test_provider_config.py` (an `AQ.` key passes; an unknown prefix still fails). Existing tests unchanged.
- **Hermetic tests**: once the maintainer's `.env` held a real Gemini key and `BENCH_MODEL`, 10 tests failed, because modules call `load_dotenv()` on import and the runtime model pinning replaced each test's requested model with the real `BENCH_MODEL`. None of them made a network call (HTTP was mocked). `tests/conftest.py` now pins the provider variables to empty values before any import, sets a dummy `OPENROUTER_API_KEY` (ChatDev's camel library only checks that the variable exists; its backend is mocked), and blocks every non-loopback socket connection, which enforces AGENTS.md rule 7. Result: 324 passed with network blocked.

---

### Record: Fixes from the First Live Gemini Smoke Test (seed, failure classification, per-model official rows)

- **ID**: DEC-043
- **Date**: 2026-11-22
- **Trigger**: The maintainer's first live smoke test (task srdd_educ_01, model gemini-3.5-flash-lite, systems mas/chatdev/single) failed on every request with HTTP 400 `Invalid JSON payload received. Unknown name "seed"`. No output was generated (0 tokens) for any system.
- **Decision**:
  1. **Seed omitted on Gemini**: Gemini's OpenAI-compatible endpoint rejects the `seed` field. `provider_supports_seed()` in `mas/core/llm.py` drops it for `generativelanguage.googleapis.com`, both in the direct client (MAS, single-agent) and in the logging proxy (ChatDev), so all systems still send identical parameters. `temperature=0` is still enforced for every call. **Deviation from AGENTS.md rule 5 ("identical seed")**: no seed is sent on Gemini, so there is no provider-side seed for any system. Runs at temperature 0 can still vary slightly, which is one reason to report repeats and CIs. Other providers still get seed 42.
  2. **Provider rejections are INFRA_ERROR**: `classify_failure` now treats provider request errors (400 / INVALID_ARGUMENT / 401 / 403 / 404) as infrastructure errors. Any live run that consumed 0 tokens and 0 calls is also INFRA_ERROR, because there is no model output to judge. Before this, the smoke run's single-agent row was stored as an **official Quality 0** result.
  3. **Official rows chosen per model**: the official-row group key was (task, system, repeat, ablation). The old OpenRouter runs on srdd_educ_01 therefore held the official slot, the Gemini MAS/ChatDev rows were marked "subsequent attempt", and `--resume` would have skipped MAS and ChatDev on that task for the Gemini benchmark. The model is now part of the key, and `--resume` only skips rows of the model being run. `scripts/make_report.py` gains `--model` (default `BENCH_MODEL`), because several models can now each have official rows. The dashboard already restricts official rows to provider gemini.
  4. **Records corrected**: the manifest was reclassified with no new records. The 3 smoke rows are now INFRA_ERROR and not official; their error text is kept for audit. `results.csv` was re-exported.
  5. **Unique evaluation IDs**: `evaluation_id` was `eval_<unix seconds>_<benchmark>`, so two batches started in the same second collided on the primary key. A 6-hex random suffix was added.
- **Tests**: `tests/test_phase8_gemini_live_fixes.py` (7 tests: seed in direct client and proxy, classification, zero-output rule, per-model official slot, resume scoping). No existing test changed.

---

### Record: Fixes from the 5-Task Gemini Pilot; Benchmark Series v2

- **ID**: DEC-044
- **Date**: 2026-11-22
- **Trigger**: The first 5-task live run (srdd_educ_01-04, srdd_work_01; MAS, ChatDev, single-agent; gemini-3.5-flash-lite) scored Quality 0 in 11 of 15 runs. Every zero came from Executability = 0. Re-running the frozen evaluator's smoke protocol on each workspace showed real start-up crashes: ChatDev left markdown fences in files, emptied `main.py`, and had syntax and `tkinter.ttk` errors; the single agent left a delimiter line in code and imported uninstalled packages (`rich`, `PyQt5`, `networkx`); MAS blocked on `input()` without stdin (EOFError) on one task and lost one task entirely because all 3 Developer answers hit the 4,000-token output cap (3,993-3,996 tokens; the Architect had planned 10 files).
- **Decision** (all generic; no task-specific content):
  1. **Parser** (`parse_delimiter_blocks`, shared by the MAS Developer and the single agent): accepts `=== END FILE: name ===` variants and quoted or backticked file names. Before, the end marker stayed in the code as a syntax error. This was our bug.
  2. **One per-call output cap for every system**: `limits.max_output_tokens: 8192` is used by the MAS Developer, the single agent and the ChatDev proxy (which was hard-capped at 4,000). The request count is unchanged.
  3. **Generic generation rules** (`GENERATION_RULES`), given to the MAS Developer and the single agent so that MAS vs single still isolates the multi-agent structure: start straight with the file blocks; at most 4 files; standard library only; catch EOFError around `input()`; `--help` exits 0. The Architect now plans at most 4 files. ChatDev keeps its published prompts (it is the as-published baseline, as in the paper).
  4. **Benchmark series**: `benchmark.series: "v2"` in config.yaml. Every new record carries `series`; rows without one are `v1`. Official rows, `--resume`, the dashboard and `make_report.py` are all scoped to the active series, so runs from different code versions never mix. **The pilot (all Gemini rows so far, including the smoke test) is series v1**: it is kept in the manifest for audit, shown only as a count on the dashboard, and is not reported as results. `results.csv` gains a `series` column.
  5. **Manifest summary**: canonical task IDs now come from `eval/tasks.json` and `eval/tasks_v2.json`. Before, v2 tasks were miscounted as "non-canonical test runs".
- **Methodological note**: these changes were made after seeing pilot results on 5 benchmark tasks. They fix generic failure modes (parsing, truncation, environment assumptions), not task content. The v2 series must be run from scratch, and v1 must not be pooled with it.
- **Tests**: `tests/test_phase8_pilot_fixes.py` (10 tests). `tests/test_phase2ad_chatdev_and_mas_fixes.py::test_production_manifest_summary_is_reconciled` changed on purpose: it pinned exact historical counts (0-3) from the production manifest, which live runs now legitimately exceed, so it now checks consistency (pairs <= completed runs per system). 341 passed.

---

### Record: Loop Fixes P1-P4 from the End-to-End Audit; Benchmark Series v3

- **ID**: DEC-045
- **Date**: 2026-11-22
- **Trigger**: The end-to-end audit (MAS_SYSTEM_GUIDE.md, section 7) traced run mas_srdd_work_01_r1_attempt2 and found that later iterations rewrite instead of refine.
- **Decision** (no extra LLM calls; all generic):
  1. **P1, current code to the Developer**: the workflow already computed the sliced context (changed files plus their AST impact set; every file under ablation A2) each iteration and then discarded it; `developer.py` assigned `uml_slice` and never used it. Now `state["context_files"]` carries the sliced files, and from iteration 2 the Developer prompt shows them in delimiter-block form (main.py first, capped at 24,000 characters, omitted files named). The Developer is asked to return only the files it changes; unreturned files stay as they are. Files named in the current test failures, review findings or crash output are added to the slice even if they were neither changed nor dependent. The Reviewer now reviews the whole current workspace (only when the patch was written there) instead of only the patch. **Effect on ablations:** A2 now changes what the model sees (all files vs the sliced set), so it measures something for the first time.
  2. **P2, class diagram to the Developer**: the Architect's `uml_class_diagram` (capped at 2,000 characters, or the relevant slice when longer) is included in the Developer prompt, so the STRUCTURED design actually constrains the code.
  3. **P3, ship the best iteration**: after each Reflection, if S_t is the best so far, the workspace is snapshotted (CheckpointManager) with its reports. When the loop ends by plateau or iteration limit and an earlier iteration scored strictly higher, that snapshot and its reports are restored (event `best_iteration_restored`). A run that ends clean always ships its final iteration. Run records gain `shipped_iteration`.
  4. **P4, wrong self-written tests**: when Developer-written tests fail, the prompt adds a generic note: decide whether the program or the test is wrong, fix a wrong test expectation, and also address review findings about missing requirements.
  5. `benchmark.series` is now `v3`. v2 results stay as they are and are not pooled with v3.
- **Tests**: `tests/test_phase8_loop_fixes.py` (9 tests, including an end-to-end workflow in which iterations 2-3 regress and iteration 1 must ship). `tests/test_phase8_pilot_fixes.py::test_current_series_from_config` updated to v3 on purpose. 350 passed.

---

### Record: Retry Temporary Provider Errors Like ChatDev; Honest Batch Summary

- **ID**: DEC-046
- **Date**: 2026-11-22
- **Trigger**: First v3 run. Gemini returned 503 "model is currently experiencing high demand" (and one 500 "Internal error") for long stretches. All 5 MAS runs and 1 single-agent run failed on their first unlucky call, while all 5 ChatDev runs completed. ChatDev's camel `ChatAgent.step` is wrapped in `@retry(wait=wait_exponential(min=5, max=60), stop=stop_after_attempt(5))`; our client had no retry at all. That asymmetry penalised MAS and the single agent for provider load, not for anything they did.
- **Decision**:
  1. `OpenRouterProvider.generate` (used by MAS and the single agent) now retries with the same policy as ChatDev: up to 5 attempts, exponential wait between 5 and 60 seconds. It retries only temporary infrastructure errors: HTTP 500/502/503/504, per-minute 429 (never the daily-quota 429), timeouts and connection errors. Request errors (400/401/403/404), model mismatches and every output-quality problem are never retried (AGENTS.md: retry infrastructure errors only). Every attempt still goes through the governor and counts against the daily request budget.
  2. The end-of-batch summary no longer prints `0.0000` and `-100%` for a system with no scored run. It prints `n/a (0 of N runs scored; K infrastructure failures, rerun with --resume)` and computes deltas only when both systems have scored runs. It is labelled "this batch only"; the dashboard and report remain the source for all official runs.
- **Records**: the failed v3 attempts are INFRA_ERROR and not official, as designed; `--resume` reruns exactly those 6 runs (5 MAS, 1 single). This change does not alter generated code or prompts, so the series stays v3.
- **Tests**: `tests/test_phase8_retry_and_summary.py` (9 tests).

---

### Record: v3 Official Results (5 tasks, after P1-P4 and the retry fix)

- **ID**: DEC-047
- **Date**: 2026-11-22
- **What ran**: `--systems mas,chatdev,single --tasks-file eval/tasks_v2.json --tasks 5 --repeats 1 --resume`, model `gemini-3.5-flash-lite`, series v3. The resume reran the 6 INFRA runs from DEC-046; Gemini still returned 503s, and the new retry absorbed every one (at most 4 retries on any call). 15 official v3 runs: 5 MAS, 5 ChatDev, 5 single.
- **Results (from results.csv; nothing estimated)**:

  | System | Quality (95% CI) | Executability | Tokens/task | Calls/task |
  |---|---|---|---|---|
  | MAS | 0.4968 [0.4383, 0.5741] | 5/5 | 16,635 | 4.8 |
  | Single agent | 0.4551 | 4/5 | 4,305 | 1.0 |
  | ChatDev | 0.2182 [0.0000, 0.4700] | 2/5 | 45,090 | 14.8 |

  MAS vs ChatDev: Wilcoxon p = 0.125, Cohen's d = 1.05. With n = 5 the smallest possible two-sided Wilcoxon p is 0.0625, so this is **not significant**; more tasks are needed.
- **v3 vs v2 for MAS (same 5 tasks)**: Quality 0.5017 -> 0.4968 (no measurable change; per-task differences are within run-to-run noise, e.g. the unchanged single agent moved 0.43 -> 0.65 on srdd_educ_02). Tokens per task 22,792 -> 16,635 (-27%), calls per task 7.2 -> 4.8 (-33%). 4 of 5 runs ended clean within 2 iterations, so P3 (best-iteration restore) did not fire; `shipped_iteration` equals the final iteration in every run.
- **Reading**: MAS Completeness and Executability are 1.0 on every task, so its Quality equals Consistency (MiniLM similarity between requirement and code). The remaining headroom is in Consistency and in the evaluator's smoke protocol, not in crashes.

---

### Record: UTF-8 Subprocess Decoding, Per-Task Budget Stop, ChatDev Failure Audit

- **ID**: DEC-048
- **Date**: 2026-11-22
- **Trigger**: 20-task v3 batch. (1) `UnicodeDecodeError: 'charmap' codec can't decode byte 0x8d / 0x8f` in subprocess reader threads. (2) MAS started `srdd_crea_03` with almost no quota left and failed mid-run on the daily ceiling. (3) ChatDev scored Quality 0 on all 13 new tasks, which needed checking before trusting any result.
- **Decision**:
  1. **UTF-8 decoding.** Every `subprocess.run(..., text=True)` in `mas/analysis/sandbox.py`, `mas/analysis/quality_tools.py`, `mas/core/checkpoints.py` and `eval/runner.py` now passes `encoding="utf-8", errors="replace"`. The sandbox forces `PYTHONIOENCODING=utf-8` on the child, but the parent decoded with the Windows cp1252 codepage, so any emoji (UTF-8 bytes 0x81/0x8d/0x8f/0x90/0x9d) killed the reader thread and returned empty stdout/stderr. Scoring uses the exit code, but the smoke protocol's CLI fallback reads stderr for `usage:` and for a traceback, so a lost stream could flip a result either way (false fail or false pass). The frozen evaluator files (`eval/neutral_evaluator.py`, `eval/checks/*`) are unchanged. **Check:** executability of all 53 official v3 rows was recomputed with the fix: 0 changed. v3 results remain valid and poolable; the series stays v3.
  2. **Per-task budget stop.** With `--stop-at-budget`, before each task the runner checks that today's remaining requests cover that task for every system still pending (`TASK_REQUEST_RESERVE`: MAS 16, ChatDev 18, single 3: observed maxima plus retry headroom). If not, it prints `[BUDGET STOP]` and stops cleanly, so no run is started that cannot finish.
- **ChatDev audit (no code change; findings for the report)**: every official v3 ChatDev workspace was rerun by hand. The zeros are genuine behaviour of unmodified ChatDev with this model, not a harness fault:
  - 7 runs: the model echoed ChatDev's literal answer template (`FILENAME` + fences), and ChatDev's own code extractor wrote a file name or a language tag as file content (e.g. `main.py` containing only `main.py`, `analyzer.py` starting with a line `python`).
  - 4 runs: a later ChatDev phase replaced a whole file with a fragment, leaving a syntax error at the last line (the full line exists earlier in the log; the reply was short, not truncated by a token cap).
  - 2 runs: an interactive menu calls `input()` without handling end-of-input and crashes under the no-input smoke protocol (`EOFError`), although the requirement text given to every system says the program must run without crashing.
  - 1 run needs `pygame` (not installed), 1 imports a module it never wrote, 1 produced no `main.py`.
  MAS avoids these by design: delimiter-block parsing, standard-library-only planning, and EOF-safe input rules. This is a validity note for the report: ChatDev's score with a small Lite model is dominated by output-format and robustness failures.
- **Interim (not final; 3 MAS, 2 ChatDev, 2 single runs still to rerun)**: MAS vs ChatDev, paired n = 17: Wilcoxon p = 0.00003, MAS higher on 16 of 17. MAS vs single agent, paired n = 17: p = 0.58, MAS higher on 9 of 17: **no significant difference from the single-agent baseline.**
- **Tests**: `tests/test_phase8_utf8_subprocess.py` (6 tests; the 4 sandbox tests fail without the fix, including a false-pass case). 365 passed.

---

### Record: Final v3 Results, 20 SRDD Tasks

- **ID**: DEC-049
- **Date**: 2026-11-23
- **What ran**: the frozen 20-task set (`eval/tasks_v2.json`, 4 tasks in each of 5 SRDD categories), model `gemini-3.5-flash-lite`, series v3, 1 repeat. Completed over 2026-11-22 and 2026-11-23 with `--resume`; every infrastructure failure was rerun, none was scored. 60 official runs: 20 per system, no missing pairs. No code changed between the batches (DEC-048 changed no score; verified).
- **Results (from results.csv; bootstrap 95% CI, 10,000 resamples)**:

  | System | Quality (95% CI) | Completeness | Executability | Consistency | Tokens/task | Calls/task | Time/task |
  |---|---|---|---|---|---|---|---|
  | MAS | 0.4929 [0.4329, 0.5488] | 1.000 | 20/20 | 0.4929 | 14,689 | 4.4 | 38 s |
  | Single agent | 0.3833 [0.2822, 0.4866] | 1.000 | 16/20 | 0.4937 | 3,815 | 1.0 | 13 s |
  | ChatDev | 0.0546 [0.0000, 0.1406] | 0.950 | 2/20 | 0.5010 | 47,191 | 14.8 | 342 s |

- **Paired tests (Wilcoxon signed-rank, n = 20)**:
  - MAS vs ChatDev: MAS higher on 19 of 20, p = 0.000004, d_z = 2.18. **Significant.**
  - MAS vs single agent: MAS higher on 12 of 20, p = 0.19, d_z = 0.40. **Not significant.**
  - Single agent vs ChatDev: higher on 15, 4 ties, p = 0.0006. **Significant.**
- **Reading**:
  - Consistency is almost identical for all three systems (0.49-0.50), so the Quality differences come entirely from executability: whether the program runs under the smoke protocol. MAS ran 20/20, the single agent 16/20, ChatDev 2/20 (failure causes in DEC-048).
  - MAS used 69% fewer tokens and 70% fewer calls than ChatDev, and 3.9x the tokens of the single agent.
  - The published iCoder figures (GPT-4o Q = 0.7924; GPT-3.5 Q = 0.6902) use a different model and task split, so they are indicative only and are not compared as a local result.
- **Limitations to state in the report**: one repeat per task; one small model; Consistency is a sentence-embedding similarity over the first 2,000 characters; the smoke protocol forces UTF-8 output (blind spot described in MAS_SYSTEM_GUIDE.md, audit section: a program that crashes on a cp1252 console can still pass); ChatDev was run unmodified apart from the pinned patch.

## DEC-050 (2026-11-23) - Frontend crash on failed runs; launch config

- **Problem**: the web UI (frontend/, port 3000) went blank about a second after loading. Failed runs in `mas.db` have `quality: null`, and the dashboard's recent-runs table checked only `!== undefined` before calling `.toFixed()`. The resulting TypeError unmounted the whole React tree, because the app has no error boundary.
- **Fix (frontend change, approved by the maintainer)**: 11 lines in DashboardOverview, MetricsTable, ComparisonsAndStats, ArtifactsInspector and ChangeRequestModal now use `!= null`, so null and undefined values show "-" or "No data" instead of crashing. Display only: no backend, evaluator or results change.
- **Verified in the browser**: all 9 sidebar pages render with no errors; the Run Visualizer for `mas_srdd_work_02_r1` shows telemetry, the event log, generated code and artifacts.
- **Added** `.claude/launch.json` with `mas-api` (uvicorn on 8000) and `mas-frontend` (Vite on 3000).
- **Known, not changed**:
  - The UI analytics aggregate every eligible live run in `mas.db` (v2, retries and v3), so its numbers differ from the official v3 table in DEC-049. Report figures come from `reports/`.
  - The Single Task Run model list still offers OpenRouter models, not the pinned Gemini model.
  - The Run Visualizer banner hard-codes "GPT-4O".

## DEC-051 (2026-11-23) - Simpler, professional web UI (maintainer request)

The maintainer found the web UI hard to understand and asked for plainer names, proper routes and a professional (not neon) theme. Frontend changes only, plus one read-only backend endpoint. No evaluator, benchmark or results change.

- **Theme**: light, neutral background with white cards and one blue accent. Done centrally: `tailwind.config.js` remaps the colour scales (dark shades become light surfaces, light shades become dark text) and `index.css` drops the glows, gradients, pulsing badges and the terminal-style monospace labels (code keeps a code font).
- **Navigation and routes**: every page has its own URL, and Back/Forward work (`App.jsx`, no new dependency).
  - `/` Overview
  - Create: `/generate` Generate a Project, `/benchmark` Run a Benchmark
  - Results: `/runs` All Runs, `/runs/<id>` Run Details, `/charts` Scores & Charts, `/compare` Compare Systems
  - Reference: `/paper` Paper Results
  - System: `/status` System Status
- **Plain terms** (the metrics themselves are unchanged): Completeness → "Complete", Executability → "Runs (without error)", Consistency → "Matches the requirement"; "Telemetry & Metrics" → "Scores & Steps"; "Agent Artifacts" → "Agent Outputs"; "Change Request" → "Change requirement"; raw statuses → Finished / Failed / Diagnostic.
- **Removed or corrected misleading content**:
  - The model pickers listed OpenRouter and GPT-4o models. They now offer "Offline test mode" (the default, no API calls) or the pinned model read from `BENCH_MODEL`.
  - A hard-coded "~12x Cheaper" and a "GPT-4o-mini cheaper arm" card that actually showed MAS's overall mean (rule 1).
  - Hard-coded "Python 3.11", OpenRouter endpoint, GPT-4o token caps and "Isolated container execution" on Settings.
  - The "(GPT-4o)" run banner.
  - Always-zero cost, Ruff, Bandit and Radon columns.
  - The `/analytics/summary` paired p-value / Cohen's d (it returns p = 1.0 and d = 0.0 for a 0.37 quality gap). The UI no longer shows it and points to `eval/stats_report.md` (DEC-049) for significance tests. The endpoint itself is not changed here.
- **Other fixes**: "Execution Repeats" on single runs (ignored by the backend) was removed. System Status called `/health`, which the dev proxy does not forward; it now calls `/api/health`. The UI fetches up to 200 runs (was 100), so the charts cover all 165.
- **New endpoint** `GET /config`: pinned model, provider host, whether a key is set (never the key), seed, temperature, database type, and today's quota use from the local ledger. No network calls. Tests: `tests/test_api_config.py` (2 tests, including that the key value never appears in the response).
- **Honesty notes in the UI**: Overview, Scores & Charts and Compare say their numbers pool every live run in `mas.db` (all series and retries); official results are in `reports/`.
- **Verified**: 367 tests pass; `vite build` succeeds; every page was checked in the browser, including the run detail tabs and Back/Forward.
- **Known, not changed**: the frontend Docker image (plain nginx) has no `/api` proxy and no fallback for page URLs, so use `npm run dev` (this was already the case before). `TokenCostChart.jsx` is no longer used.

## DEC-052 (2026-11-23) - mas.db reduced to the 60 official v3 runs (maintainer request)

- **Request**: the maintainer asked to remove the runs that failed (token/daily-limit stops, infrastructure errors, older code versions) and keep only the proper compared tests.
- **Backup first**: `mas.db` is not in git, so a full copy was saved as `archive/mas_full_backup_2026-11-23.db` (165 runs, integrity check ok). It is git-ignored (`archive/*.db`), so it stays local.
- **Kept**: the 60 runs marked `official=true, series=v3` in `results.csv` (20 MAS, 20 ChatDev, 20 single agent).
- **Removed from mas.db**: the other 105 runs and their linked rows. These were:
  - 11 superseded v3 attempts;
  - 16 v2 runs and 19 unlabelled early Gemini runs;
  - 51 OpenRouter free-model runs;
  - 5 GPT-4o diagnostics;
  - 3 offline (fake) runs.
  Also 34 orphaned debug rows (`t`, `test_proxy_run`, `eval_offline_check`, …). Totals: runs 165 → 60, agent_events 1594 → 426, model_calls 1070 → 405, metrics 1376 → 564, artifacts 364 → 106, evaluations 46 → 4.
- **Not changed**: `results.csv`, the benchmark manifest and the ledger (the official-row selection depends on the full attempt history), `eval/workspaces/`, the evaluator.
- **Effect on reports**: the regenerated `reports/dashboard_data.json` has identical official numbers; only the "exploratory" tier (older live calls) is now empty.
- **UI**: the Scores & Charts and Compare Systems pages now count every scored official run. The unfinished ChatDev run `cd_srdd_life_03_r1` scores 0, as in the report. Compare Systems is computed from the runs (three systems plus task-by-task wins) instead of `/analytics/summary`, which drops that run. The UI now matches DEC-049: Quality 0.493 / 0.055 / 0.383, MAS higher on 19/20 tasks vs ChatDev and 12/20 vs the single agent. ChatDev run times are not stored in mas.db, so the UI shows "-".
- **Verified**: 367 tests pass; `vite build` passes; pages checked in the browser.
- **Follow-up (2026-11-24, maintainer approved)**: deleted the 48 generated-code folders in `eval/workspaces/` that belonged to the removed runs (7.7 MB; the folder is git-ignored, so there is no copy). Exactly the 60 official v3 folders remain. The test suite still writes a few scratch folders there (`sim_*`, `chatdev_test_*`); they were cleared after the test run. This is a known hermeticity gap, not fixed here.

## DEC-053 (2026-11-24) - Run a generated project from the web UI (maintainer request)

- **Request**: the maintainer wanted to run or preview the generated programs from the UI, the way the scoring runs them.
- **New "Run Program" tab in Run Details** (`frontend/src/components/ProgramRunner.jsx`):
  - **Quick test**: `POST /runs/{id}/quick-test` runs the evaluator's own headless smoke protocol (`SandboxRunner.smoke_run`, same entry-point order as `icoder_metrics` v1.3, 45 s limit) and shows the pass/fail result, exit code, output and errors.
  - **Open on this computer**: `POST /runs/{id}/open` starts the program in a new console window (`cmd /k` with `CREATE_NEW_CONSOLE` on Windows) with optional command-line arguments, so interactive and tkinter programs can be used for real. Only accepted from 127.0.0.1 / ::1.
- **Safety**:
  - Both endpoints run a temporary copy, so programs that write files never change the official `eval/workspaces/` folders.
  - The environment passed to the program contains no variable whose name includes KEY, TOKEN, SECRET or PASSWORD.
  - Run folders are only looked up inside `eval/workspaces/`, `workspace/` and `workspaces/`.
  - Nothing is re-scored, and the frozen evaluator is not changed.
- **Checked on real runs**: `mas_srdd_work_02_r1` and `single_srdd_crea_01_r1` pass, and `cd_srdd_crea_01_r1` fails with `NameError: name 'main' is not defined`, matching their official executability (1, 1, 0). A real console window was opened from a throwaway test program; it ran in the copy with its arguments.
- **Tests**: `tests/test_program_runner.py` (8 tests: entry-point order, output capture, crash reporting, original folder untouched, no secrets in the environment, launcher arguments and copy folder, local-only open, unknown or escaping run IDs refused). 375 tests pass.

## DEC-054 (2026-12-15) - December experiments, analytics pairing fix, hermetic tests, IEEE paper

- **Request**: the maintainer approved the remaining live experiments (ablations A1-A4 on the first 10 tasks, MAS only; repeats 2 and 3 of all 20 tasks for MAS, ChatDev and the single agent) and asked for an IEEE-format research paper.
- **Experiment driver** (`scripts/run_december_experiments.py`): runs the existing `eval.runner` with `--resume --stop-at-budget` step by step (A1, A2, A3, A4, then repeats 2-3), counts official v3 rows in `results.csv`, sleeps until the quota reset (midnight America/Los_Angeles) when fewer than 20 requests are left, and waits 20 minutes after a provider outage. It never reruns a finished row and never retries for quality. Log: `logs/december_experiments.log` (git-ignored).
  - Real cause of the runner stalls on 15 Dec: the user-site `torchvision` 0.15.2 does not match `torch` 2.15, so loading the embedder made Windows show an "Entry Point Not Found" dialog, and the runner waited until someone clicked OK. The driver now turns off such dialogs (`SetErrorMode`, inherited by the runners); the embedder loads normally without torchvision, which MAS does not use. It also runs the embedder offline (`HF_HUB_OFFLINE=1`; the model is cached).
  - MAS system code is unchanged, so the series stays v3. Provider 503 "high demand" errors seen on 15 Dec are infrastructure errors and are retried by the existing logic.
- **Analytics fix** (`mas/api/routes.py`, `/analytics/summary`): the paired tests now pair MAS and ChatDev per task (mean over repeats) and ignore ablation runs. Before, the two lists were unpaired and of unequal length, which gave p = 1.0 and d = 0. The UI pages (`AnalyticsDashboard.jsx`, `ComparisonsAndStats.jsx`) also exclude ablation runs and average repeats per task.
- **Hermetic tests**: `eval/runner.py` now writes generated projects to `WORKSPACE_BASE` (default unchanged, `./eval/workspaces`); `tests/conftest.py` points it at a temporary folder. `scripts/run_phase2m_pilot.py` writes to `OUT_JSON`, which the pilot tests redirect. The test suite no longer creates `sim_*` / `chatdev_test_*` folders or rewrites `eval/phase2m_pilot_results.json`. No behaviour was changed, so no assertions changed.
- **Clean-ups**:
  - the `mas/core/state.py` docstring no longer says LangGraph;
  - the CLI default model is `BENCH_MODEL` (or `fake`), not the old OpenRouter free router;
  - the unused `TokenCostChart.jsx` was deleted;
  - `PAPER_MAPPING.md` "Honest gaps" was updated.
- **Paper**: `paper/build_paper.py` generates `paper/MAS_paper.tex` (IEEEtran, for Overleaf) and a two-column PDF preview from the official v3 rows of `results.csv`. Tables whose runs are not finished print NOT RUN. Re-run it after the experiments finish.
- **Known limitation, documented only**: the frozen evaluator gives Completeness 1.0 to a file that fails to parse, because it cannot count its functions. Executability still scores such a project 0, so Quality is not inflated. Not changed (AGENTS.md rule 4).

## DEC-055 (2026-12-15) - Runner record-keeping fixes; lost first attempts restored

- **What happened**: during the December ablations a runner was stopped mid-step three times:
  - once by the 4-minute time limit of a foreground diagnostic run;
  - twice by driver restarts while the 20-minute stall was being fixed.
  Two runner flaws then showed up:
  1. **Saving only at the end.** The runner wrote `benchmark_manifest.json` / `results.csv` only when a whole step finished. Tasks it had already finished were lost, and `--resume` ran them again. The re-run then became the official row, although the protocol says the official row is the first attempt without an infrastructure failure.
  2. **Reused run IDs.** `resolve_attempt_run_id` looked only at `mas.db`. DEC-052 had removed old rows there, so new runs reused old IDs and overwrote 15 old (pre-December, non-v3) manifest records.
- **Runner fixes** (`eval/runner.py`, record-keeping only; MAS agents and the evaluator are unchanged, so the series stays v3):
  - finished runs are saved before each new task starts;
  - an ID counts as taken if the manifest or `mas.db` holds it;
  - the single-agent baseline now receives the runner's workspace folder (the last test-suite leak into `eval/workspaces`).
  - Tests: `tests/test_dec055_runner_safety.py` (3 tests).
- **Repair** (`scripts/repair_manifest_dec055.py`, can be re-run safely):
  - The 15 overwritten old records were copied from git HEAD into `manifest["superseded_runs"]`. They are kept for history and take no part in official-row selection.
  - The 5 finished first attempts that were lost were restored from `mas.db`, which stores every metric and model call; the served model was checked against the pinned model. Restored records carry `restored_by`, and their `iterations` / `complexity` fields are null because `mas.db` does not store them.

  | Ablation, task | First attempt (now official) | Re-run (now a later attempt) |
  |---|---|---|
  | A1 srdd_educ_01 | 0.4497 | 0.6544 |
  | A1 srdd_educ_02 | 0.6187 | 0.6015 |
  | A1 srdd_educ_03 | 0.3414 | 0.2744 |
  | A3 srdd_educ_01 | 0.5325 | 0.5218 |
  | A3 srdd_educ_02 | 0.5466 | 0.5410 |

  Two further attempts were cut off before they finished: A1 srdd_educ_04 (by the time limit) and A3 srdd_educ_03 (by a restart). They have no score, were never in the manifest, and count as infrastructure interruptions.
- **Unchanged**: all 60 official A0 rows (repeat 1). MAS 0.4929, single agent 0.3833, ChatDev 0.0546.
- **Dialog stall**: the "Entry Point Not Found" dialog the maintainer saw comes from the user-site torchvision 0.15.2, which does not match torch 2.15. The experiment driver now turns such dialogs off (see DEC-054). Optional clean-up, not done: `pip uninstall torchvision` (MAS does not use it).

## DEC-056 (2026-12-15) - iCoder-style baseline (our reimplementation) and the head-to-head rules, fixed before any run

- **Why**: iCoder's code is not public, so its published numbers (GPT-4o, other tasks, min-max normalised Consistency) cannot be compared with ours. A fair comparison needs iCoder's method run under our conditions. The maintainer approved building it on 15 Dec 2026. Live runs need a separate go-ahead.
- **What**: `mas/baselines/icoder_style.py` (system id `icoder`), built from Sections 3.2-3.3 of the paper. Always call it "iCoder-style baseline (our reimplementation)", never "iCoder".
  - **RABot** splits the requirement into subsystems, using the paper's complexity rule. It writes user stories ("As a [role], I want to [action], so that [goal]") with acceptance criteria and a priority, and plans the Sprint backlog.
  - **Per Sprint**:
    - UMLBot draws the PlantUML use case, class, sequence and activity views. Its prompt asks for step-by-step reasoning and shows one generic format example.
    - DevBot writes the code under the UML constraints and folds in the code from earlier Sprints.
    - Then iterations i = 1..K, following the paper's eq. 1-6:
      - deterministic reverse analysis: the code dependency graph and cycles, a reverse UML from the code compared with the design UML, and a TODO/`pass` scan;
      - ReviewBot gives a decision D_i;
      - if D_i = 1, DevBot revises the code;
      - if D_i = 0, the program is tested (T_i);
      - a failed test goes back to the review stage;
      - stop when D_i = 0 and T_i = 1, or when i = K.
- **Choices the paper leaves open** (fixed here, before any run):
  - K = 3 (the paper reports that most Sprints finish in 1-3 iterations);
  - at most 3 Sprints per task, to fit the free tier;
  - T_i is the headless smoke run of the entry point;
  - if ReviewBot's output cannot be read, the deterministic findings decide;
  - if RABot's plan cannot be read, the whole requirement becomes one Sprint (no retry).
- **Fairness**: the same requirement text, provider, model, temperature 0, seed, output cap, token logger, 100,000-token per-run cap and frozen evaluator as the other systems. DevBot uses the same generic generation rules as MAS and the single agent. A test checks that the prompts contain no task names. MAS code is not changed, so the series stays v3.
- **Runner**: `--systems icoder`; the request reserve is 26 per task. `tests/test_icoder_style_baseline.py` has 8 offline tests:
  - review comes before test, and a REVISE triggers a DevBot fix;
  - a failed test goes back to review with its output;
  - at most K reviews per Sprint;
  - the Sprint cap;
  - the fallback plan;
  - the reverse analysis;
  - no task names in the prompts;
  - a runner simulation.
- **Correction**: earlier documents said that iCoder's loop had no fixed bound. That is wrong: the paper has a maximum K (eq. 6), but does not give its value. Corrected in `review_QA.md` (Q10, Q17), `PAPER_MAPPING.md` and the paper text.

### Head-to-head rules, fixed before any iCoder-style run (pre-registration)

- **Data**: 20 tasks (`eval/tasks_v2.json`), official v3 rows, ablation A0. For each task, use the mean over the repeats that both MAS and the iCoder-style baseline have completed for all 20 tasks.
- **Tests**: two-sided Wilcoxon signed-rank tests, paired by task, α = 0.05. Effect size d_z. 95% bootstrap confidence interval (10,000 resamples) for the mean difference.

| # | Claim | Measure | "MAS wins" only if |
|---|---|---|---|
| H1 | Higher quality | Quality | MAS mean is higher and p < 0.05 |
| H2 | At least as many programs run | Executability (runs that start) | MAS count ≥ iCoder-style count |
| H3 | Cheaper | Tokens per task, and LLM calls per task | MAS lower on both, p < 0.05 each |
| H4 | Better value | Quality per 1,000 tokens | MAS higher, p < 0.05 |
| H5 | Not worse (used only if H1 fails) | Mean quality difference, MAS - iCoder-style | Lower end of the 95% CI > -0.05 |

- **Verdict wording, fixed now**:
  - "MAS beats the iCoder-style baseline under identical conditions" only if H1 and H3 hold.
  - "MAS matches the iCoder-style baseline at lower cost" if H1 fails but H5 and H3 hold.
  - Otherwise report the results as they are.
  - Never write "MAS beats iCoder".
- These rules are not changed after results exist. Any change gets a new DEC entry that says so.

## DEC-057 (2026-12-15) - Go-ahead for iCoder-style live runs; repeats driver death; save after every run

- **Go-ahead**: on 15 Dec 2026 the maintainer approved the live iCoder-style runs (20 tasks × 3 repeats) "after repeats".
  - The experiments now run as one chain in a hidden window: repeats first, then `--only ICODER`.
  - The ICODER step refuses to start until all repeat-2 and repeat-3 rows exist (`REQUIRES` in the driver).
- **Early start, stopped**: the first chain was a waiter that started ICODER as soon as the repeats driver exited. That driver was already dead, so ICODER started at 14:42:59, before the repeats were done.
  - It was stopped about 10 s later, while the embedding model was still loading.
  - It made 0 model calls, and no icoder run exists in `mas.db` or the manifest.
- **Repeats driver death**: the driver and its runner disappeared at about 13:46 IST without any log message. The likeliest cause is that their minimized console window was closed.
  - The driver now runs with no window.
  - It logs its start (pid, arguments) and any crash with a traceback.
- **Save after every run**: DEC-055 saved finished runs before each new task. Two runs finished inside task 5 (`mas_srdd_work_01_r2`, 0.4729; `cd_srdd_work_01_r2`, 0.0) but were not saved when the driver died. The runner now also saves after every single finished run (test added).
- **Repair**: both runs were restored from `mas.db` by `scripts/repair_manifest_dec055.py` and are the official repeat-2 rows. The script also preserved 2 more old records that had been overwritten before the ID fix.
  - ChatDev's wall-clock time is not stored in `mas.db`, so the restored ChatDev record has `wall_clock_seconds = null`.
  - The single-agent run of that task (`single_srdd_work_01_r2`) had generated its code but was never scored. It counts as an infrastructure interruption and is re-run.

## DEC-058 (2026-12-15) - Driver crashed instead of sleeping until the quota reset

- At 15:34 IST the daily quota ran out (8 requests left) and the runner stopped cleanly. The driver then crashed while working out the reset time, because Windows Python has no time-zone data (`tzdata` is not installed), so `ZoneInfo("America/Los_Angeles")` failed.
- Nothing was lost: every finished run had already been saved. The chained ICODER step correctly refused to start, because the repeats were unfinished.
- Fix: `scripts/run_december_experiments.py` falls back to fixed UTC-8, the same fallback the quota governor already uses, so both agree on when the quota day resets. A test covers the case with no time-zone data.
- The runs that failed from provider overload (HTTP 503) are infrastructure failures and are re-run on resume, as the rules allow.

## DEC-059 (2026-12-18) - All experiments finished; head-to-head verdict; paper text

- **Finished**:
  - repeats 2 and 3 (MAS, ChatDev, single agent: 20/20 each);
  - iCoder-style baseline, 20 tasks × 3 repeats.
  - All official rows are the first non-infrastructure attempt in series v3.
  - Runs that failed from provider overload (HTTP 503) or the laptop shutting down were re-run, as the rules allow. No run was repeated to improve its score.
- **Main results (3 repeats, mean over repeats per task)**:
  - MAS 0.493, single agent 0.396, ChatDev 0.103;
  - MAS vs ChatDev: higher on 20/20 tasks, p < 0.0001;
  - MAS vs single agent: p = 0.033.
- **Head-to-head with the iCoder-style baseline (rules from DEC-056, applied unchanged)**:
  - H1 not met: 0.493 vs 0.497, p = 0.93, d_z = -0.03.
  - H2 not met: 59/60 vs 60/60 programs ran.
  - H3 met: 13,956 vs 24,421 tokens and 4.5 vs 9.8 calls per task, both p < 0.0001.
  - H4 met: 0.0445 vs 0.0284 quality per 1k tokens, p = 0.0017.
  - H5 not met: mean difference -0.004, 95% CI [-0.060, +0.052]; the lower end is below the -0.05 margin.
  - **Verdict: neither pre-registered verdict holds; the results are reported as they are.** The paper says this in its abstract, the head-to-head section and its conclusion. It never says MAS beats iCoder or the iCoder-style baseline.
- **Record fix**: `mas_srdd_educ_01_r3_attempt5` is a real failure: the Developer's output could not be parsed, so quality is 0. Its record had no `llm_calls` or `executability`.
  - They were filled in from `mas.db`: 4 recorded model calls, and executability 0 because no program was produced.
  - The record is marked with `llm_calls_source`.
- **`results.csv`**: it was accidentally overwritten by a wrong export call and was regenerated from the manifest (280 official v3 rows).
- **Paper**:
  - `paper/build_paper.py` adds a data-driven sentence on the iCoder-style result to the abstract and the conclusion, plus a paragraph interpreting Table IV. The paragraph covers equal quality, the lower cost, and why equivalence is not shown.
  - It removed one wording claim that was not backed by data.

## DEC-060 (2026-12-18) - The app shows the final official results

- **Problem**: the app loaded only the latest 200 runs from `mas.db`, and its comparison pages had no iCoder-style system, so they showed about 40 runs per system instead of 60.
- **Fix**:
  - a new read-only endpoint `GET /benchmark/official` returns the official v3 rows from `eval/benchmark_manifest.json` (listed fields only);
  - Compare Systems and Scores & Charts use these rows and include the iCoder-style column and its head-to-head;
  - All Runs loads every page of runs (302) and can filter by iCoder-style;
  - the frontend's API port can be set with `MAS_API_PORT` (default 8000), because Docker was using port 8000;
  - `.claude/launch.json` has entries for port 8001.
- **Check**: the app now shows the same numbers as the paper: quality 0.493 / 0.103 / 0.396 / 0.497 and 60 runs each. 2 tests added.

## DEC-061 (2026-12-18) - Feature checklist and format repair; series v4

- **Why**:
  - In the final results, Completeness and Executability are about 1 for both MAS and the iCoder-style baseline, so Quality is almost exactly Consistency. That holds for 98% of executed MAS runs, and the whole quality gap is a requirement-coverage gap.
  - The iCoder-style baseline turns the requirement into user stories first.
  - The only MAS run that failed (`mas_srdd_educ_01_r3_attempt5`) got two empty Developer answers (0 output tokens) and one answer it could not read, so all three attempts were used up.
- **Feature checklist** (`quality_improvements.feature_checklist`):
  - The Manager lists 3-8 user-visible features, each with a snake_case `code_name`, inside its existing call (no extra LLM call). `TaskPlan.features` normalises them, removes duplicates and keeps at most 8.
  - The Developer prompt lists them.
  - `mas/analysis/feature_coverage.py` checks the code with the AST. A feature counts only when a function, method or class with that name exists *and* has a real body (not pass, ..., a docstring or NotImplementedError). Test files do not count.
  - Missing or stub features become deterministic defects, handled by the existing single targeted repair, and the semantic review is not skipped. The result is stored in `state["feature_coverage"]`.
  - With the switch off, the Manager prompt is exactly the v3 prompt (tested).
  - **On Consistency (rule 3)**: the check never adds requirement text to comments or docstrings, and a matching name with a stub body fails. It rewards implemented features, not words. Function names chosen from the features may still affect the similarity score a little. That is why the effect must be measured on new, held-out tasks with rules fixed in advance, and reported as such.
- **Format repair** (`quality_improvements.format_repair`):
  - An empty Developer answer is a provider hiccup, so it is requested again once at once, instead of using up a validation retry.
  - An answer that is plain Python without file markers or fences is saved as `main.py` without another call. This applies only when the answer parses and defines a function or class, and only in iteration 1 or when there is no code context.
  - Only infrastructure-like failures are re-requested; no answer is re-requested for quality.
- **Series**: `benchmark.series` is now `"v4"`, so new runs never mix with the frozen v3 results. The paper and the app read v3 explicitly. `scripts/run_december_experiments.py` refuses to start unless the series is v3, and `test_current_series_from_config` now expects v4 (a deliberate change).
- **Tests**: `tests/test_dec061_feature_checklist.py` (17 offline tests).
- **Not done**: no live run has used these changes. Measuring them needs the maintainer's go-ahead and new held-out tasks.

## DEC-062 (2026-12-18) - Held-out test of MAS v4 against the iCoder-style baseline: tasks and rules fixed before any run

- **Go-ahead**: on 18 Dec 2026 the maintainer asked to "start the live test on 20 new tasks".
- **Tasks**: `eval/tasks_heldout_v4.json`, 20 tasks with IDs `srddh_*`, selected by `scripts/select_heldout_tasks.py`.
  - It uses the same method as `scripts/select_tasks.py`: 4 per major category, 40-80-word descriptions, no duplicate names.
  - The fixed seed is 20261218, and every task in `eval/tasks.json` and `eval/tasks_v2.json` is excluded. Neither system was developed or tuned on these tasks.
  - SHA-256 `6ba180d1c3f333660a8a1b7b9eb8720bd86a6267778f8d9460be1dfd8acb0594`, recorded in the manifest as `tasks_heldout_v4_sha256`.
- **Systems**:
  - MAS at series v4 (feature checklist and format repair on, DEC-061);
  - the unchanged iCoder-style baseline (DEC-056).
  - Same model (`gemini-3.5-flash-lite`), temperature, seed, output cap, token logger, per-run token cap and frozen evaluator.
  - 3 repeats per task, ablation A0.
  - The official row is the first non-infrastructure attempt, as before.
- **Rules (unchanged from DEC-056, applied to these tasks)**:
  - Two-sided paired Wilcoxon tests by task, using the mean over the 3 repeats, α = 0.05. Effect size d_z and a 95% bootstrap CI (10,000 resamples).
  - H1 higher quality: MAS mean higher and p < 0.05.
  - H2: MAS programs that run ≥ iCoder-style programs that run.
  - H3 cheaper: MAS lower on both tokens and LLM calls per task, each p < 0.05.
  - H4: higher quality per 1k tokens, p < 0.05.
  - H5 not worse: the lower end of the CI of the mean quality difference > -0.05.
- **Verdict wording (fixed now)**:
  - "MAS beats the iCoder-style baseline on held-out tasks" only if H1 and H3 hold.
  - "MAS matches it at lower cost" if H5 and H3 hold.
  - Otherwise report the results as they are.
  - Never write "MAS beats iCoder".
  - These held-out results are reported separately from the v3 results and never pooled with them.
- **What this test can and cannot show**:
  - It compares MAS v4 with the iCoder-style baseline on unseen tasks.
  - It does not, by itself, prove that the v4 changes caused any difference. That would need MAS with both switches off on the same tasks, an optional later step that is not part of this pre-registration.
- These rules are not changed after results exist. Any change gets a new DEC entry that says so.

## DEC-063 (2026-12-20) - Held-out v4 test results (rules from DEC-062, unchanged)

- **What ran**: MAS v4 and the iCoder-style baseline on the 20 held-out tasks (`eval/tasks_heldout_v4.json`), 3 repeats each, model `gemini-3.5-flash-lite`, series v4. It ran from 18 to 20 Dec 2026 over 3 quota days, with `scripts/run_heldout_v4.py`.
  - 120 official runs, 60 per system, with no missing pairs.
  - Provider 503 errors were absorbed by the existing infrastructure retry; no answer was re-requested for quality.
- **Analysis**: `scripts/analyze_heldout_v4.py`. It runs the same tests as `paper/build_paper.py` and writes `eval/heldout_v4_results.json`.
- **Results** (per-task means over the 3 repeats):
  - **H1, higher quality: not met.** MAS 0.468 vs 0.479, p = 0.52, d_z = -0.09. Each system is higher on 10 tasks.
  - **H2, programs that run: met.** 60/60 vs 60/60.
  - **H3, cheaper: met.** Tokens per run 15,357 vs 22,738 (p = 0.0002). LLM calls 4.6 vs 9.9 (p < 0.0001).
  - **H4, quality per 1k tokens: met.** 0.0362 vs 0.0228 (p < 0.0001).
  - **H5, not worse: not met.** The 95% CI of the mean quality difference is [-0.060, +0.043], and its lower end is below -0.05.
  - **Other metrics**: Completeness 1.000 vs 0.999; Consistency 0.468 vs 0.479. Quality again equals Consistency.
- **Verdict, as pre-registered**: neither pre-registered verdict holds, so the results are reported as they are.
- **What we can say**:
  - On unseen tasks, MAS v4 produced programs that all ran and were complete.
  - MAS used about 32% fewer tokens and about half the LLM calls of the iCoder-style baseline.
  - The quality difference is small and not significant.
  - The data are not precise enough to rule out MAS being up to 0.06 lower in quality.
- **What we cannot say**:
  - "MAS beats the iCoder-style baseline" or "MAS matches it": H5 failed.
  - Anything about iCoder itself.
  - That the feature checklist or format repair changed quality. The v3 and held-out results use different task sets and must not be compared or pooled (DEC-062).
- These results are reported separately from the v3 results and do not change them.

## DEC-064 (2026-12-20) - Review decks and the paper's held-out section

- **Paper**: `paper/build_paper.py` adds the section "Replication on held-out tasks".
  - It reads `eval/heldout_v4_results.json`, and prints NOT RUN if that file is missing.
  - It also adds one data-driven sentence to the abstract and the conclusion.
  - The v3 tables are unchanged; the held-out rows are never pooled with them.
- **Decks**: `presentation/deck_tools/build_review_decks.py` builds three decks:
  - Review 3 (results, 14 slides);
  - Review 4 (validation and paper, 11 slides);
  - the final internal presentation (30 slides, ending on the final result).
  - They reuse the 2nd-review design and its still-valid slides from `build_deck.py`.
  - Each deck shows a progress timeline, so every review adds to the previous one.
  - One reused slide had stale numbers (20/20 and 2/20 from one repeat); they are replaced with the 3-repeat counts (59/60 and 11/60).
- **Wording**: every slide follows the pre-registered verdicts. It says "similar quality (no significant difference)", never "matches" or "beats", for the iCoder-style comparison.
- **Q&A**: `presentation/review_QA.md` gains Q19 (held-out results) and Q20 (can MAS still beat the iCoder approach).
- **Not done**: the project report waits for the college template.

## DEC-065 (2026-12-20) - Paper LaTeX output fixed for IEEEtran

The paper compiled on Overleaf had several layout problems; all are fixed in `paper/build_paper.py`.

- `<` printed as "¡"; T1 font encoding added and `<` / `>` set in math mode.
- The cross-reference `tab:h2h` was not resolved; label names may now contain digits.
- Authors now use a single IEEE author block with one shared affiliation (no "(Guide)" label).
- Equation (1) is split over two lines.
- References use proper quotes.
- Negative numbers get real minus signs, and ranges get en dashes.
- `--help` and code names are set in typewriter font.
- The held-out and ablation tables are placed right after the head-to-head table, so the last page is no longer half empty.
- The build also writes `paper/MAS_paper_overleaf.zip` (main.tex and its figures) for Overleaf.

No numbers changed.
- Follow-up (same day): the LaTeX now follows IEEE's official conference template (version 6/27/2024).
  - Same preamble packages as the template.
  - One author block per author, as the template asks.
  - No symbols in the abstract ("p below 0.0001", "percent").
  - Table I is defined at the start of the Experimental Setup, so the wide tables no longer end up on a page of their own after the references.

## DEC-066 (2026-12-20) - Fresh-laptop setup guide, clickable paper links

- **README**: new section 0 explains how to set up the project from scratch on a new laptop:
  - tools to install, clone, virtual environment and packages;
  - `.env`;
  - the offline test run;
  - starting the API and the web app;
  - rebuilding the paper and decks;
  - the optional ChatDev setup.
- **pyproject.toml**:
  - `uvicorn` was used to start the API but was not a dependency, so a fresh install could not start it; it is now a dependency.
  - A new `slides` extra (python-pptx, pygments, pillow) holds what the deck builder needs.
  - No runtime behaviour changes.
- **Paper**: loads `hyperref` with `hidelinks`, so citations and table, figure and equation references are clickable while the IEEE look stays the same. If a conference's PDF checker rejects links, remove that one line in `paper/build_paper.py`.

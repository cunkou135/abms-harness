---
name: anomaly-recovery
description: Diagnose real Mesa build, pilot, subprocess, result, or model-code failures; choose bounded retry or generated-code repair; verify gates and return to normal scheduling.
---

# Anomaly recovery

Use this Skill only for a failed model-development gate or active runtime anomaly. Normal experiments contain no pre-injected fault.

1. Read the appropriate bounded context: `get_generated_model_failure_context` for build/test/pilot/code failures, or instance anomaly context for runtime/result failures. Use only reported source, tests, traceback, parameters, seed, logs, code hash, dependencies, and result checks.
2. Classify the failure: security/static, import/contract, generated test, pilot/invariant/reproducibility, Mesa runtime/timeout, or result/provenance. State deterministic evidence separately from LLM inference.
3. For a plausibly transient instance failure, compare one bounded `retry_instance` with repair. Retry preserves the same code hash, parameters, and seed and is limited by `max_retries`.
4. For an implementation defect, patch only a generated-model file with `apply_generated_model_patch`, using the exact model revision and an evidence-linked rationale. Never modify `backend/`, MCP, Skills, or Project State as a recovery shortcut.
5. A patch that changes scientific behavior, parameters, metrics, termination, or ODD-E meaning requires `ask_user_question` confirmation. Pure syntax/API/implementation repairs may be autonomous within the repair limit.
6. Every patch invalidates build, pilot, configuration, tasks, and results gates. Rerun static/import/pytest/traceability checks, then the reproducibility pilot. Save no mixed-code-hash experiment.
7. `skip_instance` and `stop_experiment` change completeness or scope and require explicit confirmation.
8. A runtime retry is verified only after a fresh start/run produces normal progress and valid files. A model repair is verified only after build and pilot pass; return to `experiment-preparation` to regenerate the code-hash-bound config/tasks, then to `runtime-control`.

Do not treat a changed error message as success and do not invent simulator state absent from the Mesa worker evidence.

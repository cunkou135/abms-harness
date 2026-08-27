---
name: runtime-control
description: Schedule code-hash-bound Mesa experiment instances from fresh unified state, verify subprocess outcomes and DataCollector artifacts, then perform model-independent analysis.
---

# Runtime control

Use this Skill after schema-version-2 tasks exist and no active anomaly owns control.

- Read fresh project/runtime state before every local decision. Never cache revisions or submit a preconstructed bulk action list.
- The active model code hash must equal the task code hash. If it differs, stop: build, pilot, config, and tasks must be regenerated before any mixed-version result is allowed.
- Choose only a returned legal action. Normal lifecycle is `initialize`, then `start`, then `run`. One `run` launches the generated Mesa model in a bounded subprocess and either completes with DataCollector artifacts or fails with structured evidence.
- Use the exact latest instance revision. Cancel stale decisions.
- Call `verify_last_control` after every action. A Tool return does not prove a successful experiment; completion requires registered trajectory and summary files from the same code hash.
- On `FAILED`, call anomaly detection, stop normal scheduling, and load `anomaly-recovery`.
- After verified recovery, discard the previous schedule and recompute executable work from fresh state.
- When every instance is `COMPLETED`, call deterministic generic analysis. It reads the metric and primary parameter declared by the generated model/config; it must never assume information coverage. Then write only an evidence-bounded LLM narrative.

Do not skip instances, reduce repetitions, change parameter combinations, mix model code hashes, or accept missing results without explicit user confirmation.

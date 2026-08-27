---
name: experiment-preparation
description: Convert a coarse scenario into a validated ODD-E, user-confirmed semantic agent definitions, a Mesa 3.5.1 model manifest, and a code-hash-bound experiment configuration and task graph.
---

# Experiment preparation

Use this Skill before model code generation and again after a pilot passes. MCP Tools persist and validate; the Orchestrator owns scientific semantics.

1. Read fresh project state and `input/scenario.md`. Resolve ordinary engineering choices autonomously. Never silently map an unsupported phenomenon to a different executable mechanism.
2. Generate and validate ODD-E with explicit goal, environment, agent types, state, behavior, interactions, process, parameters, termination, metrics, organization, and results. Show the valid ODD-E, obtain one human scientific approval, and record checkpoint `odde`. A structural pass is not scientific approval or proof that an engine can execute it.
3. Parse semantic Agent requirements. Select `rule-based` or `llm` autonomously for each actual type and save a semantic definition for every type. These JSON definitions guide code generation; they are not executable implementations.
4. Before creating model code, present and separately record:
   - checkpoint `metric_formulas` with `review_content.metrics`, each containing an explicit `name` and `formula` (plus interpretation when useful);
   - checkpoint `behavior_rules` with `review_content.rules`, each containing `agent_type` and the key `rule`, including activation/interaction conditions in the review summary.
   Do not ask about routine code structure. If either reviewed scientific artifact changes, obtain a fresh review.
5. Call `get_engine_capabilities`. This version supports Mesa 3.5.1. If the ODD-E cannot be represented faithfully with the reported Mesa capabilities, stop as `BLOCKED` and explain the missing capability.
6. Produce a generated-model Manifest and implementation plan. The Manifest must pin Mesa 3.5.1, name one `src.*` Mesa Model entrypoint, declare every constructor parameter with type/default/bounds, declare every required model-level metric, and document termination. Call `create_generated_model`, then stop this Skill and load `model-development`.
7. After project state is `PILOT_PASSED` and checkpoint `pilot_results` is approved, return here and generate schema-version-2 experiment config with exactly these sections: `schema_version`, `model`, `base_parameters`, `runtime`, `data_recording`, `experiment_organization`, `analysis`, and `result_delivery`.
   - `model` must repeat the active `model_id`, `engine=mesa`, `engine_version=3.5.1`, and exact active `code_hash`.
   - Every base or swept parameter must be declared by the generated Manifest. Sweep entries use `parameter` and `values`; they do not use backend field paths.
   - `runtime` supplies positive `max_steps`, bounded `timeout_seconds`, and optional `max_steps_parameter`.
   - Recorded metrics must exactly match the generated Manifest.
   - Task-group selectors use swept parameter names and dependencies must be acyclic.
   - `analysis.primary_metric` and `analysis.primary_parameter` must name declared metric and swept parameter.
   - Required outputs include `trajectory_csv` and `summary_json`.
8. Validate. Scientific changes require user confirmation. More than 256 runs require explicit confirmation. Build tasks only after validation, pilot pass, and current pilot review; then continue scheduling and analysis autonomously.

Do not write or repair model source in this Skill. Do not add a scenario-specific rule to the trusted backend.

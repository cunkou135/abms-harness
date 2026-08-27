---
name: model-development
description: Generate a faithful executable Mesa 3.5.1 model project from ODD-E, produce traceable source and tests, pass build gates and a reproducible pilot, and repair implementation defects without editing the trusted backend.
---

# Model development

Use this Skill from `MODEL_SCAFFOLDED` until `PILOT_PASSED`, including bounded implementation repair.

1. Read the current ODD-E, semantic Agent definitions, active Manifest, implementation plan, engine capabilities, and generated file list. The generated code, not the backend, must implement all scenario-specific state, behavior, interaction, space, scheduling, termination, and metrics.
2. Generate at minimum `src/__init__.py`, `src/agents.py`, `src/model.py`, `README.md`, and a pinned `requirements.txt`. The Manifest entrypoint must be a `mesa.Model` subclass whose constructor accepts `rng` plus every declared parameter. Agents inherit `mesa.Agent`; use Mesa AgentSet activation and the space appropriate to ODD-E.
3. The model owns `mesa.DataCollector` and calls it during execution. Every Manifest metric must be an actually computed numeric model reporter, not a renamed proxy unless ODD-E explicitly defines that proxy.
4. Generated code may import only the reported allowlist and must not access files, processes, networks, or the trusted project. Use MCP generated-file tools rather than editing `backend/`, `workspace/`, `runtime/`, or `results/`.
5. Generate at least four focused pytest files covering import, initialization, one or more steps, scientific invariants/metrics, and same-seed reproducibility. Add `odde_code_map.json` with mappings from ODD-E paths to real source symbols and tests.
6. Run generated-model checks. On failure, load `anomaly-recovery` and repair from exact evidence. Do not weaken tests or remove ODD-E mappings merely to obtain a pass.
7. After build passes, run a small pilot (normally 10 steps and a small valid parameter set). Pilot must contain agents, emit all finite required metrics, and reproduce identical model-level records under the same seed.
8. On pilot failure, diagnose and repair within the limit. Semantic changes require user confirmation.
9. When pilot passes, show its real parameters, seed, steps, metric trajectory/final values and reproducibility result. Obtain human scientific approval and record checkpoint `pilot_results`; do not treat a technical pass as scientific approval.
10. After pilot review, return to `experiment-preparation` for code-hash-bound experiment configuration and automatic task construction/run.

No generated model may silently fall back to an information-spread approximation or another scenario.

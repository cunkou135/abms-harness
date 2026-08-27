from __future__ import annotations

import threading
from copy import deepcopy
from pathlib import Path
from typing import Any

from .analysis import analyze_completed_results
from .anomaly import (
    anomaly_context,
    apply_recovery,
    detect_runtime_anomalies,
    verify_recovery_effect,
)
from .model_development import (
    active_model_record,
    apply_model_patch,
    create_model_scaffold,
    engine_capabilities,
    failure_context,
    list_model_files,
    model_directory,
    read_model_file,
    run_build_checks,
    run_pilot,
    validate_manifest_document,
    validate_traceability_map,
    write_model_file,
)
from .preparation import (
    build_mesa_tasks,
    derive_agent_requirements,
    slugify,
    validate_agent_definition,
    validate_mesa_experiment_config,
    validate_odde_document,
)
from .runtime_control import (
    executable_instances,
    execute_control,
    recent_events,
    runtime_snapshot,
    verify_control,
)
from .scientific_review import (
    record_scientific_review,
    require_scientific_reviews,
    scientific_review_status,
)
from .storage import (
    ACTIVE_MODEL_PATH,
    AGENT_DIR,
    AGENT_REQUIREMENTS_PATH,
    ANALYSIS_PATH,
    ANOMALIES_PATH,
    CONFIG_PATH,
    MODEL_BUILD_REPORT_PATH,
    MODEL_PILOT_REPORT_PATH,
    ODDE_PATH,
    PROJECT_ROOT,
    RESULTS_SUMMARY_PATH,
    SCENARIO_PATH,
    SCIENTIFIC_REVIEWS_PATH,
    TASKS_PATH,
    VALIDATION_PATH,
    ensure_layout,
    get_project_state,
    now_iso,
    read_json,
    reset_generated_artifacts,
    update_project_state,
    write_json,
)


class ABMSProjectService:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        ensure_layout()
        get_project_state()

    def get_project_state(self) -> dict[str, Any]:
        with self._lock:
            state = get_project_state()
            state = deepcopy(state)
            legacy_state = state.get("workflow_version") != 2
            legacy_tasks = TASKS_PATH.exists() and read_json(TASKS_PATH).get("schema_version") != 2
            if legacy_state or legacy_tasks:
                state["migration_required"] = True
                state["migration_reason"] = (
                    "existing artifacts were produced by the retired scenario-specific Mock workflow"
                )
                state["required_action"] = (
                    "ask the user to confirm reset_demo_project(confirm=true) before starting Mesa code generation"
                )
            if TASKS_PATH.exists():
                snapshot = runtime_snapshot()
                state["live_runtime_summary"] = {
                    "status_counts": snapshot["status_counts"],
                    "all_completed": snapshot["all_completed"],
                }
            state["scientific_review_status"] = scientific_review_status()
            return state

    def read_scenario(self) -> dict[str, Any]:
        with self._lock:
            if not SCENARIO_PATH.exists():
                raise FileNotFoundError("input/scenario.md is missing")
            return {
                "path": "input/scenario.md",
                "scenario": SCENARIO_PATH.read_text(encoding="utf-8"),
                "project_state": self.get_project_state(),
            }

    def read_project_artifact(self, artifact: str) -> dict[str, Any]:
        with self._lock:
            paths = {
                "odde": ODDE_PATH,
                "agent_requirements": AGENT_REQUIREMENTS_PATH,
                "experiment_config": CONFIG_PATH,
                "config_validation": VALIDATION_PATH,
                "active_model": ACTIVE_MODEL_PATH,
                "model_build_report": MODEL_BUILD_REPORT_PATH,
                "model_pilot_report": MODEL_PILOT_REPORT_PATH,
                "scientific_reviews": SCIENTIFIC_REVIEWS_PATH,
                "tasks": TASKS_PATH,
                "anomalies": ANOMALIES_PATH,
                "experiment_results": RESULTS_SUMMARY_PATH,
            }
            path = paths.get(artifact)
            if path is None:
                return {"ok": False, "reason": f"unknown artifact; choose one of {sorted(paths)}"}
            if not path.exists():
                return {"ok": False, "reason": f"artifact {artifact!r} has not been generated"}
            return {
                "ok": True,
                "artifact": artifact,
                "path": str(path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
                "content": read_json(path),
            }

    def save_odde(self, odde: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            write_json(ODDE_PATH, odde)
            validation = validate_odde_document(odde)
            state = get_project_state()
            state["artifacts"]["odde"] = True
            state["stage"] = "ODDE_VALID" if validation["valid"] else "ODDE_DRAFTED"
            update_project_state(stage=state["stage"], artifacts=state["artifacts"])
            return {
                "saved": True,
                "path": "workspace/odde.json",
                "validation": validation,
                "next_requirement": (
                    "show the valid ODD-E for human scientific review and record checkpoint odde"
                    if validation["valid"]
                    else "revise ODD-E from errors or user input"
                ),
            }

    def validate_odde(self) -> dict[str, Any]:
        with self._lock:
            if not ODDE_PATH.exists():
                return {"valid": False, "errors": ["workspace/odde.json does not exist"], "warnings": []}
            validation = validate_odde_document(read_json(ODDE_PATH))
            if validation["valid"]:
                update_project_state(stage="ODDE_VALID")
            return validation

    def parse_agent_requirements(self) -> dict[str, Any]:
        with self._lock:
            if not ODDE_PATH.exists():
                return {"ok": False, "reason": "ODD-E must be saved first"}
            review_gate = require_scientific_reviews(("odde",))
            if not review_gate["ok"]:
                return {
                    "ok": False,
                    "requires_user_confirmation": True,
                    "reason": "the current ODD-E requires human scientific review",
                    **review_gate,
                }
            try:
                requirements = derive_agent_requirements(read_json(ODDE_PATH))
            except ValueError as error:
                return {"ok": False, "reason": str(error)}
            write_json(AGENT_REQUIREMENTS_PATH, requirements)
            state = get_project_state()
            state["artifacts"]["agent_requirements"] = True
            update_project_state(stage="AGENT_REQUIREMENTS_READY", artifacts=state["artifacts"])
            return {
                "ok": True,
                "path": "workspace/agent_requirements.json",
                **requirements,
                "next_requirement": (
                    "The Orchestrator selects generation modes and drafts definitions; "
                    "the user reviews all key behavior rules at the behavior_rules checkpoint."
                ),
            }

    def _definitions(self) -> dict[str, dict[str, Any]]:
        definitions: dict[str, dict[str, Any]] = {}
        if not AGENT_DIR.exists():
            return definitions
        for path in sorted(AGENT_DIR.glob("*.json")):
            record = read_json(path)
            if record.get("validation", {}).get("valid"):
                definitions[record["agent_type"]] = record["definition"]
        return definitions

    def save_agent_definition(
        self,
        agent_type: str,
        generation_mode: str,
        definition: dict[str, Any],
        user_confirmed_mode: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            if not AGENT_REQUIREMENTS_PATH.exists():
                return {"ok": False, "reason": "parse agent requirements first"}
            requirements = read_json(AGENT_REQUIREMENTS_PATH)
            requirement = next(
                (item for item in requirements["requirements"] if item["agent_type"] == agent_type),
                None,
            )
            if requirement is None:
                return {"ok": False, "reason": "agent_type was not derived from the current ODD-E"}
            validation = validate_agent_definition(definition, requirement, generation_mode)
            record = {
                "agent_type": agent_type,
                "generation_mode": generation_mode,
                "source": (
                    "workspace/odde.json + Orchestrator LLM; scientific approval is recorded "
                    "at the behavior_rules checkpoint"
                ),
                "definition": definition,
                "validation": validation,
                "saved_at": now_iso(),
            }
            path = AGENT_DIR / f"{slugify(agent_type)}.json"
            write_json(path, record)
            if validation["valid"]:
                requirement["generation_mode"] = generation_mode
                write_json(AGENT_REQUIREMENTS_PATH, requirements)
            definitions = self._definitions()
            required_types = {item["agent_type"] for item in requirements["requirements"]}
            ready = set(definitions) == required_types
            state = get_project_state()
            modes = dict(state.get("agent_generation_modes", {}))
            if validation["valid"]:
                modes[agent_type] = generation_mode
            state["artifacts"]["agent_definitions"] = ready
            update_project_state(
                stage="AGENTS_READY" if ready else "AGENT_DEFINITIONS_PARTIAL",
                artifacts=state["artifacts"],
                agent_generation_modes=modes,
            )
            return {
                "ok": validation["valid"],
                "path": str(path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
                "validation": validation,
                "all_agent_definitions_ready": ready,
                "ready_agent_types": sorted(definitions),
                "required_agent_types": sorted(required_types),
                "mode_selected_automatically": not user_confirmed_mode,
            }

    def list_agent_definitions(self) -> dict[str, Any]:
        with self._lock:
            records = []
            for path in sorted(AGENT_DIR.glob("*.json")):
                record = read_json(path)
                records.append(
                    {
                        "path": str(path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
                        **record,
                    }
                )
            return {"agent_definitions": records}

    def get_scientific_review_status(self) -> dict[str, Any]:
        with self._lock:
            return scientific_review_status()

    def record_scientific_review(
        self,
        checkpoint: str,
        review_content: dict[str, Any],
        user_confirmed: bool,
    ) -> dict[str, Any]:
        with self._lock:
            return record_scientific_review(checkpoint, review_content, user_confirmed)

    def get_engine_capabilities(self) -> dict[str, Any]:
        with self._lock:
            return engine_capabilities()

    def create_generated_model(
        self,
        manifest: dict[str, Any],
        implementation_plan: dict[str, Any],
    ) -> dict[str, Any]:
        with self._lock:
            state = get_project_state()
            review_gate = require_scientific_reviews(
                ("odde", "metric_formulas", "behavior_rules")
            )
            if not review_gate["ok"]:
                return {
                    "ok": False,
                    "requires_user_confirmation": True,
                    "reason": "pre-generation scientific reviews are missing or stale",
                    **review_gate,
                }
            if state.get("stage") not in {
                "AGENTS_READY",
                "MODEL_SCAFFOLDED",
                "MODEL_CODE_GENERATING",
                "MODEL_BUILD_FAILED",
                "PILOT_FAILED",
            }:
                return {
                    "ok": False,
                    "reason": "valid ODD-E and all semantic agent definitions are required before code generation",
                    "current_stage": state.get("stage"),
                }
            return create_model_scaffold(manifest, implementation_plan)

    def write_generated_model_file(
        self,
        relative_path: str,
        content: str,
        purpose: str,
    ) -> dict[str, Any]:
        with self._lock:
            return write_model_file(relative_path, content, purpose)

    def list_generated_model_files(self) -> dict[str, Any]:
        with self._lock:
            return list_model_files()

    def read_generated_model_file(self, relative_path: str) -> dict[str, Any]:
        with self._lock:
            return read_model_file(relative_path)

    def validate_generated_model_manifest(self) -> dict[str, Any]:
        with self._lock:
            manifest_path = model_directory() / "model_manifest.json"
            return validate_manifest_document(read_json(manifest_path))

    def validate_generated_model_traceability(self) -> dict[str, Any]:
        with self._lock:
            return validate_traceability_map()

    def run_generated_model_checks(self, timeout_seconds: int = 60) -> dict[str, Any]:
        with self._lock:
            return run_build_checks(timeout_seconds)

    def run_generated_model_pilot(
        self,
        parameters: dict[str, Any] | None,
        seed: int,
        steps: int,
        timeout_seconds: int,
    ) -> dict[str, Any]:
        with self._lock:
            return run_pilot(parameters, seed, steps, timeout_seconds)

    def get_generated_model_failure_context(self) -> dict[str, Any]:
        with self._lock:
            return failure_context()

    def apply_generated_model_patch(
        self,
        relative_path: str,
        content: str,
        expected_revision: int,
        rationale: str,
        semantic_change: bool,
        user_confirmed: bool,
    ) -> dict[str, Any]:
        with self._lock:
            return apply_model_patch(
                relative_path,
                content,
                expected_revision,
                rationale,
                semantic_change,
                user_confirmed,
            )

    def _validate_config(self, config: dict[str, Any]) -> dict[str, Any]:
        if not ACTIVE_MODEL_PATH.exists():
            return {
                "valid": False,
                "errors": ["active generated Mesa model is missing"],
                "warnings": [],
            }
        active = active_model_record()
        if not active.get("build_passed") or not active.get("pilot_passed"):
            return {
                "valid": False,
                "errors": ["generated model must pass build and pilot gates before experiment configuration"],
                "warnings": [],
            }
        review_gate = require_scientific_reviews(("pilot_results",))
        if not review_gate["ok"]:
            return {
                "valid": False,
                "errors": ["current pilot results require human scientific review"],
                "warnings": [],
                "scientific_review_gate": review_gate,
            }
        manifest = read_json(model_directory() / "model_manifest.json")
        return validate_mesa_experiment_config(config, manifest, active)

    def save_experiment_config(self, config: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            write_json(CONFIG_PATH, config)
            validation = self._validate_config(config)
            write_json(VALIDATION_PATH, validation)
            state = get_project_state()
            state["artifacts"]["experiment_config"] = True
            state["artifacts"]["config_valid"] = validation["valid"]
            update_project_state(
                stage="CONFIG_VALID" if validation["valid"] else "CONFIG_DRAFTED",
                artifacts=state["artifacts"],
            )
            return {
                "saved": True,
                "path": "workspace/experiment_config.json",
                "validation": validation,
                "important_semantic_changes_require_user_confirmation": True,
            }

    def validate_experiment_config(self) -> dict[str, Any]:
        with self._lock:
            if not CONFIG_PATH.exists():
                return {"valid": False, "errors": ["experiment config is missing"], "warnings": []}
            validation = self._validate_config(read_json(CONFIG_PATH))
            write_json(VALIDATION_PATH, validation)
            state = get_project_state()
            state["artifacts"]["config_valid"] = validation["valid"]
            update_project_state(
                stage="CONFIG_VALID" if validation["valid"] else "CONFIG_DRAFTED",
                artifacts=state["artifacts"],
            )
            return validation

    def build_experiment_tasks(self, user_confirmed_large_run: bool = False) -> dict[str, Any]:
        with self._lock:
            if not CONFIG_PATH.exists():
                return {"ok": False, "reason": "experiment config is missing"}
            config = read_json(CONFIG_PATH)
            validation = self._validate_config(config)
            if not validation["valid"]:
                return {"ok": False, "reason": "configuration is not valid", "validation": validation}
            if validation.get("estimated_instances", 0) > 256 and not user_confirmed_large_run:
                return {
                    "ok": False,
                    "requires_user_confirmation": True,
                    "reason": "the experiment expands to more than 256 Mesa runs",
                    "estimated_instances": validation["estimated_instances"],
                }
            try:
                active = active_model_record()
                manifest = read_json(model_directory() / "model_manifest.json")
                tasks = build_mesa_tasks(config, manifest, active)
            except ValueError as error:
                return {"ok": False, "reason": str(error)}
            write_json(TASKS_PATH, tasks)
            write_json(ANOMALIES_PATH, {"anomalies": []})
            state = get_project_state()
            state["artifacts"]["tasks"] = True
            update_project_state(
                stage="TASKS_READY",
                artifacts=state["artifacts"],
                task_counts={
                    "groups": len(tasks["task_groups"]),
                    "instances": len(tasks["instances"]),
                },
            )
            return {
                "ok": True,
                "engine": "mesa",
                "model_id": tasks["model_id"],
                "model_code_hash": tasks["model_code_hash"],
                "task_groups": tasks["task_groups"],
                "instance_count": len(tasks["instances"]),
                "instances": tasks["instances"],
                "fault_injection": None,
                "note": "normal Mesa experiments contain no pre-injected anomaly",
            }

    def get_runtime_state(self) -> dict[str, Any]:
        with self._lock:
            if not TASKS_PATH.exists():
                return {"ok": False, "reason": "experiment tasks have not been built"}
            return {"ok": True, **runtime_snapshot()}

    def list_executable_instances(self) -> dict[str, Any]:
        with self._lock:
            if not TASKS_PATH.exists():
                return {"executable_instances": [], "blocked_instances": [], "reason": "tasks not built"}
            return executable_instances()

    def control_instance(
        self,
        instance_id: str,
        action: str,
        expected_revision: int,
    ) -> dict[str, Any]:
        with self._lock:
            if not CONFIG_PATH.exists() or not TASKS_PATH.exists():
                return {"ok": False, "reason": "valid config and tasks are required"}
            return execute_control(
                instance_id,
                action,
                expected_revision,
                read_json(CONFIG_PATH),
            )

    def verify_last_control(self, instance_id: str) -> dict[str, Any]:
        with self._lock:
            return verify_control(instance_id)

    def read_run_events(self, instance_id: str | None, limit: int) -> dict[str, Any]:
        with self._lock:
            return {"events": recent_events(instance_id, limit)}

    def detect_anomalies(self) -> dict[str, Any]:
        with self._lock:
            return detect_runtime_anomalies()

    def get_anomaly_context(self, instance_id: str) -> dict[str, Any]:
        with self._lock:
            return anomaly_context(instance_id)

    def apply_recovery_action(
        self,
        instance_id: str,
        recovery_action: str,
        expected_revision: int,
        rationale: str,
        user_confirmed: bool,
    ) -> dict[str, Any]:
        with self._lock:
            return apply_recovery(
                instance_id,
                recovery_action,
                expected_revision,
                read_json(CONFIG_PATH),
                rationale,
                user_confirmed,
            )

    def verify_recovery(self, instance_id: str) -> dict[str, Any]:
        with self._lock:
            return verify_recovery_effect(instance_id)

    def analyze_results(self) -> dict[str, Any]:
        with self._lock:
            result = analyze_completed_results()
            if result.get("ok"):
                state = get_project_state()
                state["artifacts"]["results"] = True
                update_project_state(
                    stage="ANALYSIS_READY",
                    artifacts=state["artifacts"],
                    result_complete=True,
                )
            return result

    def save_analysis_narrative(self, markdown: str) -> dict[str, Any]:
        with self._lock:
            if not RESULTS_SUMMARY_PATH.exists():
                return {"ok": False, "reason": "run analyze_results first"}
            if len(markdown.strip()) < 80:
                return {
                    "ok": False,
                    "reason": "analysis narrative is too short to connect the actual results to the experiment goal",
                }
            ANALYSIS_PATH.write_text(markdown.strip() + "\n", encoding="utf-8")
            state = get_project_state()
            state["artifacts"]["analysis"] = True
            update_project_state(stage="COMPLETE", artifacts=state["artifacts"])
            return {
                "ok": True,
                "path": "results/experiment_summary.md",
                "project_complete": True,
            }

    def reset_demo_project(self, confirm: bool) -> dict[str, Any]:
        with self._lock:
            if not confirm:
                return {
                    "ok": False,
                    "confirmation_required": True,
                    "reason": "reset deletes generated ODD-E, config, runtime, and results but preserves source and input",
                }
            reset_generated_artifacts()
            return {"ok": True, "project_state": get_project_state()}

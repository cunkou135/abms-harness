from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent
INPUT_DIR = PROJECT_ROOT / "input"
WORKSPACE_DIR = PROJECT_ROOT / "workspace"
AGENT_DIR = WORKSPACE_DIR / "agents"
GENERATED_MODELS_DIR = PROJECT_ROOT / "generated_models"
RUNTIME_DIR = PROJECT_ROOT / "runtime"
ENGINE_DIR = RUNTIME_DIR / "engine_states"
LOG_DIR = RUNTIME_DIR / "logs"
RESULTS_DIR = PROJECT_ROOT / "results"
RUN_RESULTS_DIR = RESULTS_DIR / "runs"

SCENARIO_PATH = INPUT_DIR / "scenario.md"
PROJECT_STATE_PATH = RUNTIME_DIR / "project_state.json"
ODDE_PATH = WORKSPACE_DIR / "odde.json"
AGENT_REQUIREMENTS_PATH = WORKSPACE_DIR / "agent_requirements.json"
CONFIG_PATH = WORKSPACE_DIR / "experiment_config.json"
VALIDATION_PATH = WORKSPACE_DIR / "config_validation.json"
ACTIVE_MODEL_PATH = WORKSPACE_DIR / "active_model.json"
MODEL_BUILD_REPORT_PATH = WORKSPACE_DIR / "model_build_report.json"
MODEL_PILOT_REPORT_PATH = WORKSPACE_DIR / "model_pilot_report.json"
SCIENTIFIC_REVIEWS_PATH = WORKSPACE_DIR / "scientific_reviews.json"
TASKS_PATH = RUNTIME_DIR / "tasks.json"
EVENTS_PATH = RUNTIME_DIR / "events.jsonl"
CONTROL_TRACE_PATH = RUNTIME_DIR / "control_trace.jsonl"
ANOMALIES_PATH = RUNTIME_DIR / "anomalies.json"
REPAIR_TRACE_PATH = RUNTIME_DIR / "repair_trace.jsonl"
PROVENANCE_PATH = RUNTIME_DIR / "provenance.jsonl"
RESULTS_SUMMARY_PATH = RESULTS_DIR / "experiment_results.json"
RESULTS_CSV_PATH = RESULTS_DIR / "summary.csv"
RESULTS_PLOT_PATH = RESULTS_DIR / "experiment_plot.png"
ANALYSIS_PATH = RESULTS_DIR / "experiment_summary.md"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_layout() -> None:
    for directory in (
        INPUT_DIR,
        WORKSPACE_DIR,
        AGENT_DIR,
        GENERATED_MODELS_DIR,
        RUNTIME_DIR,
        ENGINE_DIR,
        LOG_DIR,
        RESULTS_DIR,
        RUN_RESULTS_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        if default is not None:
            return default
        raise FileNotFoundError(path)
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temporary.replace(path)


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                records.append(json.loads(line))
    return records


def initial_project_state() -> dict[str, Any]:
    return {
        "project_id": "agent-generated-abms",
        "workflow_version": 2,
        "stage": "SCENARIO_READY",
        "revision": 1,
        "artifacts": {
            "scenario": SCENARIO_PATH.exists(),
            "odde": False,
            "agent_requirements": False,
            "agent_definitions": False,
            "generated_model": False,
            "model_build_passed": False,
            "model_pilot_passed": False,
            "scientific_reviews": False,
            "experiment_config": False,
            "config_valid": False,
            "tasks": False,
            "results": False,
            "analysis": False,
        },
        "agent_generation_modes": {},
        "active_model": None,
        "model_revision": 0,
        "model_code_hash": None,
        "model_repair_count": 0,
        "task_counts": {"groups": 0, "instances": 0},
        "runtime": {
            "running_instances": [],
            "completed_instances": [],
            "blocked_instances": [],
        },
        "current_anomaly": None,
        "result_complete": False,
        "updated_at": now_iso(),
    }


def get_project_state() -> dict[str, Any]:
    ensure_layout()
    if not PROJECT_STATE_PATH.exists():
        write_json(PROJECT_STATE_PATH, initial_project_state())
    return read_json(PROJECT_STATE_PATH)


def update_project_state(**changes: Any) -> dict[str, Any]:
    state = get_project_state()
    for key, value in changes.items():
        state[key] = value
    state["revision"] = int(state.get("revision", 0)) + 1
    state["updated_at"] = now_iso()
    write_json(PROJECT_STATE_PATH, state)
    return state


def update_artifacts(**changes: bool) -> dict[str, Any]:
    state = get_project_state()
    state["artifacts"].update(changes)
    state["revision"] += 1
    state["updated_at"] = now_iso()
    write_json(PROJECT_STATE_PATH, state)
    return state


def reset_generated_artifacts() -> None:
    """Remove only files and directories owned by this prototype, never input/ or source."""
    known_files = (
        ODDE_PATH,
        AGENT_REQUIREMENTS_PATH,
        CONFIG_PATH,
        VALIDATION_PATH,
        ACTIVE_MODEL_PATH,
        MODEL_BUILD_REPORT_PATH,
        MODEL_PILOT_REPORT_PATH,
        SCIENTIFIC_REVIEWS_PATH,
        TASKS_PATH,
        EVENTS_PATH,
        CONTROL_TRACE_PATH,
        ANOMALIES_PATH,
        REPAIR_TRACE_PATH,
        PROVENANCE_PATH,
        RESULTS_SUMMARY_PATH,
        RESULTS_CSV_PATH,
        RESULTS_PLOT_PATH,
        RESULTS_DIR / "coverage_by_parameter.png",
        ANALYSIS_PATH,
    )
    for path in known_files:
        if path.exists():
            path.unlink()
    for directory in (AGENT_DIR, GENERATED_MODELS_DIR, ENGINE_DIR, LOG_DIR, RUN_RESULTS_DIR):
        if directory.exists():
            shutil.rmtree(directory)
    ensure_layout()
    write_json(PROJECT_STATE_PATH, initial_project_state())

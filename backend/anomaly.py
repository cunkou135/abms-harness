from __future__ import annotations

import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any

from .model_development import active_model_record
from .runtime_control import _find_instance, _record_event, load_tasks, recent_events
from .simulator import initialize_engine
from .storage import (
    ANOMALIES_PATH,
    LOG_DIR,
    PROJECT_ROOT,
    TASKS_PATH,
    get_project_state,
    now_iso,
    read_json,
    update_project_state,
    write_json,
)


def _load_anomalies() -> dict[str, Any]:
    return read_json(ANOMALIES_PATH, {"anomalies": []})


def _save_anomalies(data: dict[str, Any]) -> None:
    write_json(ANOMALIES_PATH, data)


def _active_for_instance(data: dict[str, Any], instance_id: str) -> dict[str, Any] | None:
    for anomaly in reversed(data["anomalies"]):
        if anomaly["instance_id"] == instance_id and anomaly["status"] != "RESOLVED":
            return anomaly
    return None


def _downstream_groups(tasks: dict[str, Any], source_group: str) -> list[str]:
    affected: set[str] = set()
    frontier = [source_group]
    while frontier:
        current = frontier.pop()
        for group_id, group in tasks["task_groups"].items():
            if current in group.get("depends_on", []) and group_id not in affected:
                affected.add(group_id)
                frontier.append(group_id)
    return sorted(affected)


def detect_runtime_anomalies() -> dict[str, Any]:
    tasks = load_tasks()
    data = _load_anomalies()
    detected: list[dict[str, Any]] = []
    for instance in tasks["instances"]:
        if _active_for_instance(data, instance["instance_id"]):
            continue
        anomaly_type: str | None = None
        evidence: list[str] = []
        if instance["status"] == "FAILED":
            failure = instance.get("failure") or {}
            anomaly_type = failure.get("category", "RUNTIME_ERROR")
            evidence = [
                f"unified instance status={instance['status']}",
                f"failure type={failure.get('error_type')}",
                f"failure message={failure.get('message')}",
                f"model_code_hash={instance.get('model_code_hash')}",
            ]
        elif instance["status"] == "COMPLETED":
            missing = [
                path
                for path in instance.get("result_files", [])
                if not (PROJECT_ROOT / Path(path)).exists()
            ]
            if not instance.get("result_generated") or missing:
                anomaly_type = "RESULT_MISSING"
                evidence = [
                    f"result_generated={instance.get('result_generated')}",
                    f"missing_files={missing}",
                ]
        if anomaly_type is None:
            continue
        anomaly = {
            "anomaly_id": f"anomaly-{uuid.uuid4()}",
            "instance_id": instance["instance_id"],
            "task_group": instance["task_group"],
            "anomaly_type": anomaly_type,
            "status": "DETECTED",
            "detected_at": now_iso(),
            "progress_at_detection": instance["progress"],
            "instance_revision_at_detection": instance["revision"],
            "model_id": instance.get("model_id"),
            "model_revision": instance.get("model_revision"),
            "model_code_hash": instance.get("model_code_hash"),
            "evidence": evidence,
            "direct_impact": [instance["instance_id"]],
            "affected_task_groups": _downstream_groups(tasks, instance["task_group"]),
            "recovery_action": None,
            "recovery_baseline_progress": None,
            "resolved_at": None,
        }
        data["anomalies"].append(anomaly)
        instance["execution_phase"] = "ANOMALY"
        instance["last_control_result"] = anomaly_type
        instance["revision"] += 1
        instance["updated_at"] = now_iso()
        _record_event(instance, "ANOMALY_DETECTED", deepcopy(anomaly))
        detected.append(anomaly)
    if detected:
        write_json(TASKS_PATH, tasks)
        _save_anomalies(data)
        update_project_state(stage="ANOMALY", current_anomaly=detected[0]["anomaly_id"])
    return {
        "detected": detected,
        "watch": [],
        "active_anomalies": [
            anomaly for anomaly in data["anomalies"] if anomaly["status"] != "RESOLVED"
        ],
    }


def anomaly_context(instance_id: str) -> dict[str, Any]:
    tasks = load_tasks()
    instance = _find_instance(tasks, instance_id)
    data = _load_anomalies()
    anomaly = _active_for_instance(data, instance_id)
    if anomaly is None:
        raise ValueError(f"no active anomaly for {instance_id}")
    log_path = LOG_DIR / f"{instance_id}.log"
    log_lines = log_path.read_text(encoding="utf-8").splitlines()[-80:] if log_path.exists() else []
    group = tasks["task_groups"][instance["task_group"]]
    allowed: list[dict[str, Any]] = []
    if instance["recovery_count"] < instance["max_retries"]:
        allowed.append(
            {
                "action": "retry_instance",
                "requires_user_confirmation": False,
                "effect": "reinitialize this exact code hash, seed, and parameters and attempt the run once more",
            }
        )
    allowed.extend(
        [
            {
                "action": "repair_generated_model",
                "requires_user_confirmation": False,
                "effect": (
                    "use generated-model failure context and patch tools; a changed code hash invalidates "
                    "existing tasks and requires build, pilot, and task reconstruction"
                ),
            },
            {
                "action": "skip_instance",
                "requires_user_confirmation": True,
                "effect": "mark this result incomplete; dependent groups remain blocked",
            },
            {
                "action": "stop_experiment",
                "requires_user_confirmation": True,
                "effect": "stop every unfinished instance",
            },
        ]
    )
    return {
        "anomaly": deepcopy(anomaly),
        "instance": deepcopy(instance),
        "experiment_condition": deepcopy(instance.get("model_parameters", {})),
        "recent_events": recent_events(instance_id, 20),
        "local_log_tail": log_lines,
        "task_dependencies": deepcopy(group.get("depends_on", [])),
        "affected_task_groups": deepcopy(anomaly["affected_task_groups"]),
        "result_file_status": {
            path: (PROJECT_ROOT / Path(path)).exists() for path in instance.get("result_files", [])
        },
        "allowed_recovery_actions": allowed,
        "diagnostic_boundary": (
            "Reason only from this Mesa worker failure, generated source, tests, current code hash, and local logs. "
            "Do not invent simulator state."
        ),
    }


def apply_recovery(
    instance_id: str,
    recovery_action: str,
    expected_revision: int,
    config: dict[str, Any],
    rationale: str,
    user_confirmed: bool,
) -> dict[str, Any]:
    tasks = load_tasks()
    instance = _find_instance(tasks, instance_id)
    data = _load_anomalies()
    anomaly = _active_for_instance(data, instance_id)
    if anomaly is None:
        return {"ok": False, "reason": "no active anomaly exists for this instance"}
    if instance["revision"] != expected_revision:
        return {
            "ok": False,
            "stale_decision": True,
            "reason": "instance changed after recovery was selected; rebuild anomaly context",
            "expected_revision": expected_revision,
            "current_revision": instance["revision"],
        }
    if recovery_action == "repair_generated_model":
        return {
            "ok": False,
            "model_repair_required": True,
            "reason": (
                "call get_generated_model_failure_context and apply_generated_model_patch; "
                "then rerun build and pilot gates and rebuild tasks"
            ),
        }
    if recovery_action not in {"retry_instance", "skip_instance", "stop_experiment"}:
        return {"ok": False, "reason": "unsupported recovery action"}
    if recovery_action in {"skip_instance", "stop_experiment"} and not user_confirmed:
        return {
            "ok": False,
            "requires_user_confirmation": True,
            "reason": "this action changes experiment completeness or scope",
        }
    if recovery_action == "retry_instance":
        if instance["recovery_count"] >= instance["max_retries"]:
            return {"ok": False, "reason": "automatic recovery limit reached"}
        snapshot = initialize_engine(instance, config, active_model_record())
        instance["status"] = "INITIALIZED"
        instance["execution_phase"] = "RECOVERY_INITIALIZED"
        instance["progress"] = snapshot["progress"]
        instance["failure"] = None
        instance["recovery_count"] += 1
    elif recovery_action == "skip_instance":
        instance["status"] = "SKIPPED"
        instance["execution_phase"] = "SKIPPED"
    else:
        for item in tasks["instances"]:
            if item["status"] != "COMPLETED":
                item["status"] = "STOPPED"
                item["execution_phase"] = "STOPPED"
                item["revision"] += 1
                item["updated_at"] = now_iso()

    instance["revision"] += 1
    instance["updated_at"] = now_iso()
    instance["last_control_result"] = f"RECOVERY_{recovery_action.upper()}"
    anomaly["status"] = "RECOVERY_APPLIED"
    anomaly["recovery_action"] = recovery_action
    anomaly["recovery_rationale"] = rationale
    anomaly["recovery_applied_at"] = now_iso()
    anomaly["recovery_baseline_progress"] = instance["progress"]
    write_json(TASKS_PATH, tasks)
    _save_anomalies(data)
    event = _record_event(
        instance,
        "RECOVERY_APPLIED",
        {"recovery_action": recovery_action, "rationale": rationale},
    )
    return {
        "ok": True,
        "recovery_action": recovery_action,
        "instance": deepcopy(instance),
        "event": event,
        "verification_required": recovery_action == "retry_instance",
    }


def verify_recovery_effect(instance_id: str) -> dict[str, Any]:
    tasks = load_tasks()
    instance = _find_instance(tasks, instance_id)
    data = _load_anomalies()
    anomaly = _active_for_instance(data, instance_id)
    if anomaly is None:
        resolved = [
            item
            for item in data["anomalies"]
            if item["instance_id"] == instance_id and item["status"] == "RESOLVED"
        ]
        return {
            "verified": bool(resolved),
            "already_resolved": bool(resolved),
            "anomaly": resolved[-1] if resolved else None,
        }
    if anomaly["status"] != "RECOVERY_APPLIED":
        return {"verified": False, "reason": "a recovery action has not been applied"}
    baseline = float(anomaly.get("recovery_baseline_progress") or 0.0)
    state_normal = instance["status"] in {"RUNNING", "COMPLETED"}
    progress_resumed = instance["progress"] > baseline or instance["status"] == "COMPLETED"
    result_ok = True
    if instance["status"] == "COMPLETED":
        result_ok = instance["result_generated"] and all(
            (PROJECT_ROOT / Path(path)).exists() for path in instance["result_files"]
        )
    verified = state_normal and progress_resumed and result_ok
    if verified:
        anomaly["status"] = "RESOLVED"
        anomaly["resolved_at"] = now_iso()
        _save_anomalies(data)
        _record_event(instance, "RECOVERY_VERIFIED", {"anomaly_id": anomaly["anomaly_id"]})
        update_project_state(stage="RUNNING", current_anomaly=None)
        reason = "Mesa execution returned to a normal state and produced verified progress or results"
    else:
        reason = "recovery is not yet verified; start and run the reinitialized instance, then check again"
    return {
        "verified": verified,
        "instance_id": instance_id,
        "status": instance["status"],
        "progress": instance["progress"],
        "baseline_progress": baseline,
        "result_ok": result_ok,
        "reason": reason,
    }


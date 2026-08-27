from __future__ import annotations

import uuid
from copy import deepcopy
from typing import Any

from .model_development import active_model_record
from .simulator import advance_engine, initialize_engine
from .storage import (
    CONTROL_TRACE_PATH,
    EVENTS_PATH,
    TASKS_PATH,
    append_jsonl,
    get_project_state,
    now_iso,
    read_json,
    read_jsonl,
    update_project_state,
    write_json,
)


NORMAL_ACTIONS: dict[str, tuple[str, ...]] = {
    "CREATED": ("initialize",),
    "INITIALIZED": ("start", "stop"),
    "RUNNING": ("run", "pause", "stop"),
    "PAUSED": ("resume", "stop"),
    "FAILED": ("retry", "stop"),
    "STOPPED": (),
    "COMPLETED": (),
    "SKIPPED": (),
}


def load_tasks() -> dict[str, Any]:
    return read_json(TASKS_PATH)


def _find_instance(tasks: dict[str, Any], instance_id: str) -> dict[str, Any]:
    for instance in tasks["instances"]:
        if instance["instance_id"] == instance_id:
            return instance
    raise ValueError(f"unknown instance_id {instance_id!r}")


def _refresh_group_statuses(tasks: dict[str, Any]) -> None:
    for group_id, group in tasks["task_groups"].items():
        statuses = [
            instance["status"]
            for instance in tasks["instances"]
            if instance["task_group"] == group_id
        ]
        if statuses and all(status == "COMPLETED" for status in statuses):
            group["status"] = "COMPLETED"
        elif any(status in {"RUNNING", "PAUSED", "INITIALIZED"} for status in statuses):
            group["status"] = "ACTIVE"
        elif any(status in {"FAILED", "STOPPED", "SKIPPED"} for status in statuses):
            group["status"] = "ATTENTION_REQUIRED"
        else:
            group["status"] = "PENDING"


def dependencies_satisfied(tasks: dict[str, Any], instance: dict[str, Any]) -> bool:
    group = tasks["task_groups"][instance["task_group"]]
    return all(
        tasks["task_groups"][dependency]["status"] == "COMPLETED"
        for dependency in group["depends_on"]
    )


def _record_event(
    instance: dict[str, Any], event_type: str, details: dict[str, Any] | None = None
) -> dict[str, Any]:
    event = {
        "timestamp": now_iso(),
        "instance_id": instance["instance_id"],
        "task_group": instance["task_group"],
        "event_type": event_type,
        "status": instance["status"],
        "execution_phase": instance["execution_phase"],
        "progress": instance["progress"],
        "revision": instance["revision"],
        "details": details or {},
    }
    append_jsonl(EVENTS_PATH, event)
    return event


def _record_control(
    instance: dict[str, Any], action: str, before: dict[str, Any], result: str
) -> None:
    append_jsonl(
        CONTROL_TRACE_PATH,
        {
            "timestamp": now_iso(),
            "tool": "control_instance",
            "action": action,
            "instance_id": instance["instance_id"],
            "status_before": before["status"],
            "status_after": instance["status"],
            "progress_before": before["progress"],
            "progress_after": instance["progress"],
            "revision_before": before["revision"],
            "revision_after": instance["revision"],
            "result": result,
            "model_code_hash": instance["model_code_hash"],
        },
    )


def runtime_snapshot(tasks: dict[str, Any] | None = None) -> dict[str, Any]:
    tasks = tasks or load_tasks()
    _refresh_group_statuses(tasks)
    instances = deepcopy(tasks["instances"])
    counts: dict[str, int] = {}
    for instance in instances:
        counts[instance["status"]] = counts.get(instance["status"], 0) + 1
    return {
        "engine": tasks.get("engine"),
        "engine_version": tasks.get("engine_version"),
        "model_id": tasks.get("model_id"),
        "model_revision": tasks.get("model_revision"),
        "model_code_hash": tasks.get("model_code_hash"),
        "task_groups": deepcopy(tasks["task_groups"]),
        "instances": instances,
        "status_counts": counts,
        "all_completed": bool(instances)
        and all(instance["status"] == "COMPLETED" for instance in instances),
        "updated_at": now_iso(),
    }


def executable_instances(tasks: dict[str, Any] | None = None) -> dict[str, Any]:
    tasks = tasks or load_tasks()
    _refresh_group_statuses(tasks)
    executable: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    for instance in tasks["instances"]:
        actions = list(NORMAL_ACTIONS.get(instance["status"], ()))
        dependency_ok = dependencies_satisfied(tasks, instance)
        if instance["status"] == "CREATED" and not dependency_ok:
            group = tasks["task_groups"][instance["task_group"]]
            blocked.append(
                {
                    "instance_id": instance["instance_id"],
                    "reason": "task dependencies not completed",
                    "depends_on": group["depends_on"],
                }
            )
            continue
        if actions:
            executable.append(
                {
                    "instance_id": instance["instance_id"],
                    "task_group": instance["task_group"],
                    "status": instance["status"],
                    "progress": instance["progress"],
                    "revision": instance["revision"],
                    "legal_actions": actions,
                    "sweep_values": deepcopy(instance.get("sweep_values", {})),
                    "seed": instance["seed"],
                    "failure": deepcopy(instance.get("failure")),
                }
            )
    return {"executable_instances": executable, "blocked_instances": blocked}


def _update_project_runtime(tasks: dict[str, Any]) -> None:
    state = get_project_state()
    running = [
        instance["instance_id"]
        for instance in tasks["instances"]
        if instance["status"] in {"RUNNING", "PAUSED", "INITIALIZED"}
    ]
    completed = [
        instance["instance_id"]
        for instance in tasks["instances"]
        if instance["status"] == "COMPLETED"
    ]
    blocked = executable_instances(tasks)["blocked_instances"]
    failed = [
        instance["instance_id"] for instance in tasks["instances"] if instance["status"] == "FAILED"
    ]
    if len(completed) == len(tasks["instances"]):
        stage = "RUNS_COMPLETED"
    elif failed:
        stage = "RUNTIME_ATTENTION_REQUIRED"
    else:
        stage = "RUNNING"
    update_project_state(
        stage=stage,
        runtime={
            "running_instances": running,
            "completed_instances": completed,
            "blocked_instances": [item["instance_id"] for item in blocked],
            "failed_instances": failed,
        },
    )


def execute_control(
    instance_id: str,
    action: str,
    expected_revision: int,
    config: dict[str, Any],
) -> dict[str, Any]:
    tasks = load_tasks()
    _refresh_group_statuses(tasks)
    instance = _find_instance(tasks, instance_id)
    active_model = active_model_record()
    if tasks.get("model_code_hash") != active_model.get("code_hash"):
        return {
            "ok": False,
            "stale_model": True,
            "reason": "generated model changed after tasks were built; rebuild the experiment tasks",
            "task_code_hash": tasks.get("model_code_hash"),
            "active_code_hash": active_model.get("code_hash"),
        }
    if instance["revision"] != expected_revision:
        return {
            "ok": False,
            "stale_decision": True,
            "reason": "instance state changed after the control decision; reschedule from fresh state",
            "instance_id": instance_id,
            "expected_revision": expected_revision,
            "current_revision": instance["revision"],
            "current_status": instance["status"],
        }
    if action not in NORMAL_ACTIONS.get(instance["status"], ()):
        return {
            "ok": False,
            "stale_decision": False,
            "reason": f"action {action!r} is illegal from status {instance['status']}",
            "legal_actions": list(NORMAL_ACTIONS.get(instance["status"], ())),
        }
    if action == "initialize" and not dependencies_satisfied(tasks, instance):
        return {
            "ok": False,
            "stale_decision": True,
            "reason": "task dependency changed or is not complete; reschedule",
        }

    before = {
        "status": instance["status"],
        "progress": instance["progress"],
        "revision": instance["revision"],
    }
    action_id = f"action-{uuid.uuid4()}"
    details: dict[str, Any] = {}

    if action == "initialize":
        snapshot = initialize_engine(instance, config, active_model)
        instance["status"] = "INITIALIZED"
        instance["execution_phase"] = "INITIALIZED"
        instance["progress"] = snapshot["progress"]
        instance["failure"] = None
        result = "INITIALIZED"
    elif action == "start":
        instance["status"] = "RUNNING"
        instance["execution_phase"] = "RUNNING"
        instance["attempts"] += 1
        result = "RUNNING"
    elif action == "run":
        simulation_result = advance_engine(instance_id)
        details = simulation_result
        instance["progress"] = simulation_result["after"]["progress"]
        if simulation_result["completed"]:
            instance["status"] = "COMPLETED"
            instance["execution_phase"] = "COMPLETED"
            instance["current_step"] = instance["max_steps"]
            instance["result_generated"] = True
            instance["result_files"] = simulation_result["result_files"]
            instance["failure"] = None
            result = "COMPLETED"
        else:
            instance["status"] = "FAILED"
            instance["execution_phase"] = "RUNTIME_FAILED"
            instance["failure"] = simulation_result.get("failure")
            result = instance["failure"].get("category", "RUNTIME_ERROR")
    elif action == "pause":
        instance["status"] = "PAUSED"
        instance["execution_phase"] = "PAUSED"
        result = "PAUSED"
    elif action == "resume":
        instance["status"] = "RUNNING"
        instance["execution_phase"] = "RUNNING"
        result = "RUNNING"
    elif action == "stop":
        instance["status"] = "STOPPED"
        instance["execution_phase"] = "STOPPED"
        result = "STOPPED"
    elif action == "retry":
        if instance["recovery_count"] >= instance["max_retries"]:
            return {
                "ok": False,
                "reason": "retry limit reached",
                "recovery_count": instance["recovery_count"],
                "max_retries": instance["max_retries"],
            }
        snapshot = initialize_engine(instance, config, active_model)
        instance["status"] = "INITIALIZED"
        instance["execution_phase"] = "RECOVERY_INITIALIZED"
        instance["progress"] = snapshot["progress"]
        instance["failure"] = None
        instance["recovery_count"] += 1
        result = "READY_TO_RESTART"
    else:  # pragma: no cover
        raise AssertionError(action)

    instance["revision"] += 1
    instance["updated_at"] = now_iso()
    instance["last_control_result"] = result
    instance["last_control"] = {
        "action_id": action_id,
        "action": action,
        "submitted_at": now_iso(),
        "expected_status": {
            "initialize": "INITIALIZED",
            "start": "RUNNING",
            "run": "COMPLETED_OR_FAILED",
            "pause": "PAUSED",
            "resume": "RUNNING",
            "stop": "STOPPED",
            "retry": "INITIALIZED",
        }[action],
        "progress_before": before["progress"],
        "progress_after": instance["progress"],
        "result": result,
    }
    _refresh_group_statuses(tasks)
    write_json(TASKS_PATH, tasks)
    event = _record_event(instance, f"CONTROL_{action.upper()}", details)
    _record_control(instance, action, before, result)
    _update_project_runtime(tasks)
    return {
        "ok": True,
        "stale_decision": False,
        "action_id": action_id,
        "instance": deepcopy(instance),
        "event": event,
        "feedback_requires_verification": True,
        "anomaly_assessment_required": instance["status"] == "FAILED",
    }


def verify_control(instance_id: str) -> dict[str, Any]:
    tasks = load_tasks()
    instance = _find_instance(tasks, instance_id)
    control = instance.get("last_control")
    if not control:
        return {"verified": False, "reason": "instance has no control action to verify"}
    action = control["action"]
    status_ok = {
        "initialize": instance["status"] == "INITIALIZED",
        "start": instance["status"] == "RUNNING",
        "pause": instance["status"] == "PAUSED",
        "resume": instance["status"] == "RUNNING",
        "stop": instance["status"] == "STOPPED",
        "retry": instance["status"] == "INITIALIZED",
        "run": instance["status"] == "COMPLETED",
    }[action]
    result_ok = True
    reason = "control effect matches the latest unified state"
    if action == "run" and instance["status"] == "COMPLETED":
        result_ok = instance["result_generated"] and len(instance["result_files"]) >= 2
        if not result_ok:
            reason = "Mesa run completed but required result files were not recorded"
    elif action == "run" and instance["status"] == "FAILED":
        status_ok = False
        reason = "Mesa run failed; use anomaly context and do not claim successful progress"
    elif not status_ok:
        reason = "latest unified status does not match the control expectation"
    return {
        "verified": bool(status_ok and result_ok),
        "instance_id": instance_id,
        "action_id": control["action_id"],
        "action": action,
        "current_status": instance["status"],
        "current_progress": instance["progress"],
        "result_generated": instance["result_generated"],
        "failure": deepcopy(instance.get("failure")),
        "reason": reason,
    }


def recent_events(instance_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    events = read_jsonl(EVENTS_PATH)
    if instance_id is not None:
        events = [event for event in events if event["instance_id"] == instance_id]
    return events[-max(1, min(limit, 100)) :]


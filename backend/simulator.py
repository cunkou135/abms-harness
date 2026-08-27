from __future__ import annotations

from pathlib import Path
from typing import Any

from .model_development import _run_worker, model_directory
from .storage import (
    ENGINE_DIR,
    LOG_DIR,
    PROJECT_ROOT,
    RUN_RESULTS_DIR,
    now_iso,
    read_json,
    write_json,
)


def _engine_path(instance_id: str) -> Path:
    return ENGINE_DIR / f"{instance_id}.json"


def _log_path(instance_id: str) -> Path:
    return LOG_DIR / f"{instance_id}.log"


def engine_snapshot(engine: dict[str, Any]) -> dict[str, Any]:
    return {
        "instance_id": engine["instance_id"],
        "status": engine["status"],
        "progress": engine["progress"],
        "model_id": engine["model_id"],
        "model_revision": engine["model_revision"],
        "model_code_hash": engine["model_code_hash"],
        "failure": engine.get("failure"),
    }


def initialize_engine(
    instance: dict[str, Any],
    config: dict[str, Any],
    active_model: dict[str, Any],
) -> dict[str, Any]:
    if not active_model.get("build_passed") or not active_model.get("pilot_passed"):
        raise ValueError("active generated model has not passed build and pilot gates")
    if instance.get("model_id") != active_model["model_id"]:
        raise ValueError("task instance refers to a different generated model")
    if instance.get("model_code_hash") != active_model["code_hash"]:
        raise ValueError("task instance code hash is stale; rebuild tasks after model repair")
    runtime = config.get("runtime", {})
    engine = {
        "instance_id": instance["instance_id"],
        "model_id": active_model["model_id"],
        "model_revision": active_model["revision"],
        "model_code_hash": active_model["code_hash"],
        "parameters": instance["model_parameters"],
        "seed": instance["seed"],
        "max_steps": instance.get("max_steps", runtime.get("max_steps", 100)),
        "timeout_seconds": int(runtime.get("timeout_seconds", 120)),
        "status": "INITIALIZED",
        "progress": 0.0,
        "failure": None,
        "result_files": [],
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    write_json(_engine_path(instance["instance_id"]), engine)
    _log_path(instance["instance_id"]).write_text(
        (
            f"{now_iso()} initialized engine=mesa model={active_model['model_id']} "
            f"revision={active_model['revision']} code_hash={active_model['code_hash']} "
            f"seed={instance['seed']}\n"
        ),
        encoding="utf-8",
    )
    return engine_snapshot(engine)


def load_engine(instance_id: str) -> dict[str, Any]:
    return read_json(_engine_path(instance_id))


def advance_engine(instance_id: str) -> dict[str, Any]:
    engine = load_engine(instance_id)
    before = engine_snapshot(engine)
    payload = {
        "instance_id": instance_id,
        "parameters": engine["parameters"],
        "seed": engine["seed"],
        "max_steps": engine["max_steps"],
        "model_code_hash": engine["model_code_hash"],
        "output_dir": str(RUN_RESULTS_DIR),
    }
    try:
        result = _run_worker(
            "run",
            model_directory(engine["model_id"]),
            payload,
            timeout_seconds=engine["timeout_seconds"],
        )
    except Exception as error:
        result = {
            "ok": False,
            "category": "PROCESS_EXECUTION_ERROR",
            "error_type": type(error).__name__,
            "message": str(error),
        }

    with _log_path(instance_id).open("a", encoding="utf-8") as handle:
        process = result.get("process", {})
        handle.write(
            f"{now_iso()} mesa_run ok={result.get('ok')} category={result.get('category')}\n"
        )
        if process.get("stdout_tail"):
            handle.write("--- stdout ---\n" + process["stdout_tail"] + "\n")
        if process.get("stderr_tail"):
            handle.write("--- stderr ---\n" + process["stderr_tail"] + "\n")

    if result.get("ok"):
        engine["status"] = "COMPLETED"
        engine["progress"] = 1.0
        engine["failure"] = None
        result_files = [
            str(Path(path).resolve().relative_to(PROJECT_ROOT)).replace("\\", "/")
            for path in result["result_files"]
        ]
        engine["result_files"] = result_files
        event_type = "RUN_COMPLETED"
    else:
        engine["status"] = "FAILED"
        engine["failure"] = {
            "category": result.get("category", "RUNTIME_ERROR"),
            "error_type": result.get("error_type"),
            "message": result.get("message", "Mesa worker failed"),
            "traceback": result.get("traceback"),
            "process": result.get("process"),
        }
        result_files = []
        event_type = engine["failure"]["category"]
    engine["updated_at"] = now_iso()
    write_json(_engine_path(instance_id), engine)
    return {
        "event_type": event_type,
        "progress_changed": bool(result.get("ok")),
        "before": before,
        "after": engine_snapshot(engine),
        "completed": bool(result.get("ok")),
        "failed": not bool(result.get("ok")),
        "failure": engine.get("failure"),
        "result_files": result_files,
        "summary": result.get("summary"),
    }


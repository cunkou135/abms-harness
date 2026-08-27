from __future__ import annotations

import ast
import hashlib
import importlib.metadata
import json
import os
import re
import subprocess
import sys
import tempfile
from difflib import unified_diff
from pathlib import Path, PurePosixPath
from typing import Any

from .storage import (
    ACTIVE_MODEL_PATH,
    ANOMALIES_PATH,
    GENERATED_MODELS_DIR,
    MODEL_BUILD_REPORT_PATH,
    MODEL_PILOT_REPORT_PATH,
    LOG_DIR,
    ODDE_PATH,
    PROJECT_ROOT,
    PROVENANCE_PATH,
    REPAIR_TRACE_PATH,
    TASKS_PATH,
    append_jsonl,
    get_project_state,
    now_iso,
    read_json,
    read_jsonl,
    update_project_state,
    write_json,
)


MESA_VERSION = "3.5.1"
MAX_REPAIRS = 5
WORKER_PATH = Path(__file__).with_name("mesa_worker.py")
MODEL_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
ALLOWED_SUFFIXES = {".py", ".json", ".md", ".txt"}
ALLOWED_TOP_LEVEL = {"src", "tests", "README.md", "requirements.txt", "odde_code_map.json"}
ALLOWED_IMPORT_ROOTS = {
    "__future__",
    "abc",
    "collections",
    "dataclasses",
    "enum",
    "functools",
    "itertools",
    "json",
    "math",
    "mesa",
    "networkx",
    "numpy",
    "operator",
    "random",
    "statistics",
    "typing",
    "src",
    "pytest",
}
DENIED_CALLS = {
    "breakpoint",
    "compile",
    "eval",
    "exec",
    "open",
    "__import__",
}


def engine_capabilities() -> dict[str, Any]:
    try:
        installed = importlib.metadata.version("mesa")
    except importlib.metadata.PackageNotFoundError:
        installed = None
    return {
        "engines": [
            {
                "name": "mesa",
                "required_version": MESA_VERSION,
                "installed_version": installed,
                "available": installed == MESA_VERSION,
                "language": "python",
                "capabilities": [
                    "mesa.Model and mesa.Agent",
                    "AgentSet activation",
                    "discrete, network, and continuous spaces",
                    "DataCollector model and agent reporters",
                    "seeded single-run execution",
                    "parameter-sweep execution through the project task layer",
                ],
                "execution_contract": (
                    "The generated model must expose a mesa.Model subclass, accept keyword parameters "
                    "plus rng, own a DataCollector, implement step(), and collect every required metric."
                ),
            }
        ],
        "selection_policy": (
            "Use Mesa 3.5.1 for this Windows Python prototype. Unsupported engine or version requests "
            "must be reported as BLOCKED rather than semantically mapped to another model."
        ),
    }


def _parameter_default(spec: dict[str, Any]) -> Any:
    return spec.get("default")


def _value_matches_schema(value: Any, spec: dict[str, Any]) -> bool:
    value_type = spec.get("type")
    if value_type == "integer":
        valid = isinstance(value, int) and not isinstance(value, bool)
    elif value_type == "number":
        valid = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif value_type == "boolean":
        valid = isinstance(value, bool)
    elif value_type == "string":
        valid = isinstance(value, str)
    else:
        return False
    if not valid:
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in spec and value < spec["minimum"]:
            return False
        if "maximum" in spec and value > spec["maximum"]:
            return False
    if "enum" in spec and value not in spec["enum"]:
        return False
    return True


def validate_manifest_document(manifest: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    required = {
        "schema_version",
        "model_id",
        "engine",
        "entrypoint",
        "parameter_schema",
        "required_metrics",
        "termination",
    }
    missing = sorted(required - set(manifest))
    if missing:
        errors.append(f"manifest missing fields: {missing}")

    model_id = manifest.get("model_id")
    if not isinstance(model_id, str) or not MODEL_ID_PATTERN.fullmatch(model_id):
        errors.append("model_id must match ^[a-z][a-z0-9_]{2,63}$")

    engine = manifest.get("engine", {})
    if engine.get("name") != "mesa":
        errors.append("engine.name must be 'mesa' for this implementation")
    if engine.get("version") != MESA_VERSION:
        errors.append(f"engine.version must be pinned to {MESA_VERSION}")
    installed = engine_capabilities()["engines"][0]["installed_version"]
    if installed != MESA_VERSION:
        errors.append(f"Mesa {MESA_VERSION} is required but installed version is {installed!r}")

    entrypoint = manifest.get("entrypoint", {})
    module = entrypoint.get("module")
    class_name = entrypoint.get("class")
    if not isinstance(module, str) or not module.startswith("src."):
        errors.append("entrypoint.module must be a generated module below src, such as src.model")
    if not isinstance(class_name, str) or not class_name.isidentifier():
        errors.append("entrypoint.class must be a Python class identifier")

    schema = manifest.get("parameter_schema")
    if not isinstance(schema, dict) or not schema:
        errors.append("parameter_schema must be a non-empty object")
    else:
        for name, spec in schema.items():
            if not isinstance(name, str) or not name.isidentifier():
                errors.append(f"parameter name {name!r} must be a Python identifier")
                continue
            if not isinstance(spec, dict) or "type" not in spec or "default" not in spec:
                errors.append(f"parameter_schema.{name} requires type and default")
            elif not _value_matches_schema(_parameter_default(spec), spec):
                errors.append(f"parameter_schema.{name}.default violates its declared schema")

    metrics = manifest.get("required_metrics")
    if not isinstance(metrics, list) or not metrics:
        errors.append("required_metrics must contain at least one model-level metric")
    else:
        seen: set[str] = set()
        for index, metric in enumerate(metrics):
            if not isinstance(metric, dict):
                errors.append(f"required_metrics[{index}] must be an object")
                continue
            name = metric.get("name")
            if not isinstance(name, str) or not name.isidentifier():
                errors.append(f"required_metrics[{index}].name must be a Python identifier")
            elif name in seen:
                errors.append(f"duplicate required metric {name!r}")
            else:
                seen.add(name)
            if metric.get("level") != "model":
                errors.append(f"required metric {name!r} must use level='model'")

    termination = manifest.get("termination", {})
    if not isinstance(termination.get("default_max_steps"), int) or termination.get(
        "default_max_steps", 0
    ) < 1:
        errors.append("termination.default_max_steps must be a positive integer")
    if "stopping_condition" not in termination:
        warnings.append("termination.stopping_condition is not documented")
    return {"valid": not errors, "errors": errors, "warnings": warnings}


def _active_record() -> dict[str, Any]:
    if not ACTIVE_MODEL_PATH.exists():
        raise FileNotFoundError("no active generated model; create a model scaffold first")
    return read_json(ACTIVE_MODEL_PATH)


def active_model_record() -> dict[str, Any]:
    return _active_record()


def model_directory(model_id: str | None = None) -> Path:
    record = _active_record()
    selected = model_id or record["model_id"]
    if selected != record["model_id"]:
        raise ValueError("only the active generated model may be changed or executed")
    path = (GENERATED_MODELS_DIR / selected).resolve()
    if path.parent != GENERATED_MODELS_DIR.resolve():
        raise ValueError("invalid generated model path")
    return path


def _safe_relative_path(relative_path: str) -> PurePosixPath:
    normalized = PurePosixPath(relative_path.replace("\\", "/"))
    if normalized.is_absolute() or ".." in normalized.parts or not normalized.parts:
        raise ValueError("generated file path must be relative and remain inside the active model")
    if normalized.parts[0] not in ALLOWED_TOP_LEVEL:
        raise ValueError(f"generated file must be below one of {sorted(ALLOWED_TOP_LEVEL)}")
    if normalized.parts[0] in {"README.md", "requirements.txt", "odde_code_map.json"} and len(
        normalized.parts
    ) != 1:
        raise ValueError("generated root metadata names must refer to one file, not a directory")
    if normalized.suffix not in ALLOWED_SUFFIXES:
        raise ValueError(f"unsupported generated file suffix {normalized.suffix!r}")
    return normalized


def _model_hash(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.name.endswith(".pyc"):
            continue
        relative = path.relative_to(directory).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _record_provenance(event: str, details: dict[str, Any]) -> None:
    append_jsonl(PROVENANCE_PATH, {"timestamp": now_iso(), "event": event, **details})


def create_model_scaffold(
    manifest: dict[str, Any], implementation_plan: dict[str, Any]
) -> dict[str, Any]:
    validation = validate_manifest_document(manifest)
    if not validation["valid"]:
        return {"ok": False, "validation": validation}
    if not isinstance(implementation_plan, dict) or not implementation_plan:
        return {"ok": False, "reason": "implementation_plan must be a non-empty LLM-produced object"}
    model_id = manifest["model_id"]
    directory = GENERATED_MODELS_DIR / model_id
    if directory.exists() or ACTIVE_MODEL_PATH.exists():
        return {
            "ok": False,
            "reason": "a generated model already exists; reset the demo or continue editing the active model",
        }
    (directory / "src").mkdir(parents=True)
    (directory / "tests").mkdir(parents=True)
    write_json(directory / "model_manifest.json", manifest)
    write_json(directory / "implementation_plan.json", implementation_plan)
    record = {
        "model_id": model_id,
        "directory": directory.relative_to(PROJECT_ROOT).as_posix(),
        "revision": 1,
        "code_hash": _model_hash(directory),
        "build_passed": False,
        "pilot_passed": False,
        "repair_count": 0,
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    write_json(ACTIVE_MODEL_PATH, record)
    state = get_project_state()
    artifacts = dict(state.get("artifacts", {}))
    artifacts.update(
        {"generated_model": True, "model_build_passed": False, "model_pilot_passed": False}
    )
    update_project_state(
        stage="MODEL_SCAFFOLDED",
        artifacts=artifacts,
        active_model=model_id,
        model_revision=1,
        model_code_hash=record["code_hash"],
        model_repair_count=0,
    )
    _record_provenance(
        "MODEL_SCAFFOLDED",
        {"model_id": model_id, "revision": 1, "manifest_validation": validation},
    )
    return {
        "ok": True,
        "model": record,
        "manifest_validation": validation,
        "next": "LLM must generate src files, tests, README, requirements, and odde_code_map.json",
    }


def write_model_file(relative_path: str, content: str, purpose: str) -> dict[str, Any]:
    record = _active_record()
    relative = _safe_relative_path(relative_path)
    if len(content) > 200_000:
        return {"ok": False, "reason": "one generated file may not exceed 200000 characters"}
    directory = model_directory()
    path = directory.joinpath(*relative.parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    previous_hash = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
    path.write_text(content.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    record["revision"] += 1
    record["code_hash"] = _model_hash(directory)
    record["build_passed"] = False
    record["pilot_passed"] = False
    record["updated_at"] = now_iso()
    write_json(ACTIVE_MODEL_PATH, record)
    state = get_project_state()
    artifacts = dict(state.get("artifacts", {}))
    artifacts.update(
        {
            "model_build_passed": False,
            "model_pilot_passed": False,
            "config_valid": False,
            "tasks": False,
            "results": False,
            "analysis": False,
        }
    )
    update_project_state(
        stage="MODEL_CODE_GENERATING",
        artifacts=artifacts,
        model_revision=record["revision"],
        model_code_hash=record["code_hash"],
    )
    _record_provenance(
        "MODEL_FILE_WRITTEN",
        {
            "model_id": record["model_id"],
            "revision": record["revision"],
            "path": relative.as_posix(),
            "purpose": purpose,
            "previous_hash": previous_hash,
            "new_hash": hashlib.sha256(path.read_bytes()).hexdigest(),
        },
    )
    return {
        "ok": True,
        "path": path.relative_to(PROJECT_ROOT).as_posix(),
        "model_revision": record["revision"],
        "code_hash": record["code_hash"],
        "gates_invalidated": ["build", "pilot"],
    }


def list_model_files() -> dict[str, Any]:
    directory = model_directory()
    files = []
    for path in sorted(directory.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and not path.name.endswith(".pyc"):
            files.append(
                {
                    "path": path.relative_to(directory).as_posix(),
                    "bytes": path.stat().st_size,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            )
    return {"model": _active_record(), "files": files}


def read_model_file(relative_path: str) -> dict[str, Any]:
    relative = _safe_relative_path(relative_path)
    path = model_directory().joinpath(*relative.parts)
    if not path.exists() or not path.is_file():
        return {"ok": False, "reason": "generated model file does not exist"}
    return {"ok": True, "path": relative.as_posix(), "content": path.read_text(encoding="utf-8")}


def _static_check(directory: Path) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    python_files = sorted([*directory.joinpath("src").rglob("*.py"), *directory.joinpath("tests").rglob("*.py")])
    if not python_files:
        errors.append({"category": "BUILD_ERROR", "message": "no generated Python files exist"})
    for path in python_files:
        relative = path.relative_to(directory).as_posix()
        source = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source, filename=relative)
            compile(tree, relative, "exec")
        except SyntaxError as error:
            errors.append(
                {
                    "category": "BUILD_ERROR",
                    "file": relative,
                    "line": error.lineno,
                    "message": error.msg,
                }
            )
            continue
        for node in ast.walk(tree):
            roots: list[str] = []
            if isinstance(node, ast.Import):
                roots = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                roots = [node.module.split(".")[0]]
            for root in roots:
                if root not in ALLOWED_IMPORT_ROOTS:
                    errors.append(
                        {
                            "category": "SECURITY_POLICY_ERROR",
                            "file": relative,
                            "line": getattr(node, "lineno", None),
                            "message": f"import root {root!r} is not allowed in generated model code",
                        }
                    )
            if isinstance(node, ast.Call):
                name = node.func.id if isinstance(node.func, ast.Name) else None
                if name in DENIED_CALLS:
                    errors.append(
                        {
                            "category": "SECURITY_POLICY_ERROR",
                            "file": relative,
                            "line": getattr(node, "lineno", None),
                            "message": f"call to {name}() is not allowed in generated model code",
                        }
                    )
    required = [
        "src/__init__.py",
        "src/agents.py",
        "src/model.py",
        "README.md",
        "requirements.txt",
        "odde_code_map.json",
    ]
    for relative in required:
        if not (directory / relative).exists():
            errors.append({"category": "BUILD_ERROR", "file": relative, "message": "required file missing"})
    tests = list(directory.joinpath("tests").glob("test_*.py"))
    if len(tests) < 4:
        errors.append(
            {
                "category": "TEST_SUITE_INCOMPLETE",
                "message": "at least four generated test files are required",
            }
        )
    return {"passed": not errors, "errors": errors, "warnings": warnings}


def _parse_worker_output(stdout: str) -> dict[str, Any]:
    marker = "__ABMS_RESULT__"
    for line in reversed(stdout.splitlines()):
        if line.startswith(marker):
            return json.loads(line[len(marker) :])
    return {"ok": False, "category": "WORKER_PROTOCOL_ERROR", "message": "worker returned no result marker"}


def _run_worker(
    command: str,
    directory: Path,
    payload: dict[str, Any] | None = None,
    timeout_seconds: int = 60,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="abms-worker-") as temporary:
        payload_path = Path(temporary) / "payload.json"
        write_json(payload_path, payload or {})
        environment = dict(os.environ)
        environment["PYTHONNOUSERSITE"] = "1"
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        try:
            completed = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(WORKER_PATH),
                    command,
                    "--model-dir",
                    str(directory),
                    "--payload",
                    str(payload_path),
                ],
                cwd=PROJECT_ROOT,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            return {
                "ok": False,
                "category": "PROCESS_TIMEOUT",
                "message": f"Mesa worker exceeded {timeout_seconds} seconds",
                "process": {
                    "returncode": None,
                    "stdout_tail": (error.stdout or "")[-8000:]
                    if isinstance(error.stdout, str)
                    else "",
                    "stderr_tail": (error.stderr or "")[-8000:]
                    if isinstance(error.stderr, str)
                    else "",
                },
            }
    result = _parse_worker_output(completed.stdout)
    result["process"] = {
        "returncode": completed.returncode,
        "stdout_tail": completed.stdout[-8000:],
        "stderr_tail": completed.stderr[-8000:],
    }
    return result


def _pytest(directory: Path, timeout_seconds: int) -> dict[str, Any]:
    environment = dict(os.environ)
    environment["PYTHONNOUSERSITE"] = "1"
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONPATH"] = str(directory)
    try:
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "pytest", "-q", "tests"],
            cwd=directory,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
        )
        return {
            "passed": completed.returncode == 0,
            "returncode": completed.returncode,
            "stdout_tail": completed.stdout[-12000:],
            "stderr_tail": completed.stderr[-12000:],
        }
    except subprocess.TimeoutExpired as error:
        return {
            "passed": False,
            "category": "TEST_TIMEOUT",
            "stdout_tail": (error.stdout or "")[-12000:] if isinstance(error.stdout, str) else "",
            "stderr_tail": (error.stderr or "")[-12000:] if isinstance(error.stderr, str) else "",
        }


def validate_traceability_map() -> dict[str, Any]:
    directory = model_directory()
    path = directory / "odde_code_map.json"
    if not path.exists():
        return {"valid": False, "errors": ["odde_code_map.json is missing"]}
    document = read_json(path)
    mappings = document.get("mappings", []) if isinstance(document, dict) else []
    errors: list[str] = []
    if not mappings:
        errors.append("odde_code_map.json must contain mappings")
    for index, mapping in enumerate(mappings):
        if not isinstance(mapping, dict):
            errors.append(f"mappings[{index}] must be an object")
            continue
        for field in ("odde_path", "file", "symbol", "test"):
            if not mapping.get(field):
                errors.append(f"mappings[{index}] missing {field}")
        source_path = directory / str(mapping.get("file", ""))
        test_path = directory / str(mapping.get("test", ""))
        if not source_path.is_file():
            errors.append(f"mappings[{index}] source file does not exist")
        else:
            try:
                tree = ast.parse(source_path.read_text(encoding="utf-8"))
                symbol_parts = str(mapping.get("symbol", "")).split(".")
                symbol_found = False
                if len(symbol_parts) == 1:
                    symbol_found = any(
                        isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                        and node.name == symbol_parts[0]
                        for node in tree.body
                    )
                elif len(symbol_parts) == 2:
                    symbol_found = any(
                        isinstance(node, ast.ClassDef)
                        and node.name == symbol_parts[0]
                        and any(
                            isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                            and child.name == symbol_parts[1]
                            for child in node.body
                        )
                        for node in tree.body
                    )
                if not symbol_found:
                    errors.append(f"mappings[{index}] symbol not found in source AST")
            except SyntaxError:
                errors.append(f"mappings[{index}] source file cannot be parsed")
        if not test_path.is_file():
            errors.append(f"mappings[{index}] test file does not exist")
    return {"valid": not errors, "errors": errors, "mapping_count": len(mappings)}


def run_build_checks(timeout_seconds: int = 60) -> dict[str, Any]:
    directory = model_directory()
    static = _static_check(directory)
    traceability = validate_traceability_map()
    contract: dict[str, Any] = {"ok": False, "skipped": True}
    tests: dict[str, Any] = {"passed": False, "skipped": True}
    if static["passed"]:
        contract = _run_worker("contract", directory, timeout_seconds=timeout_seconds)
        tests = _pytest(directory, timeout_seconds)
    passed = bool(static["passed"] and traceability["valid"] and contract.get("ok") and tests["passed"])
    report = {
        "generated_at": now_iso(),
        "model_id": _active_record()["model_id"],
        "model_revision": _active_record()["revision"],
        "code_hash": _model_hash(directory),
        "passed": passed,
        "static": static,
        "traceability": traceability,
        "contract": contract,
        "tests": tests,
    }
    write_json(MODEL_BUILD_REPORT_PATH, report)
    record = _active_record()
    record["code_hash"] = report["code_hash"]
    record["build_passed"] = passed
    record["pilot_passed"] = False
    record["updated_at"] = now_iso()
    write_json(ACTIVE_MODEL_PATH, record)
    state = get_project_state()
    artifacts = dict(state.get("artifacts", {}))
    artifacts.update({"model_build_passed": passed, "model_pilot_passed": False})
    update_project_state(
        stage="MODEL_TESTED" if passed else "MODEL_BUILD_FAILED",
        artifacts=artifacts,
        model_code_hash=record["code_hash"],
        model_revision=record["revision"],
    )
    _record_provenance(
        "MODEL_BUILD_CHECKED",
        {"model_id": record["model_id"], "revision": record["revision"], "passed": passed},
    )
    return report


def run_pilot(
    parameters: dict[str, Any] | None = None,
    seed: int = 1729,
    steps: int = 10,
    timeout_seconds: int = 60,
) -> dict[str, Any]:
    record = _active_record()
    if not record.get("build_passed"):
        return {"ok": False, "reason": "model build and generated tests must pass before pilot"}
    manifest = read_json(model_directory() / "model_manifest.json")
    resolved = {
        name: spec["default"] for name, spec in manifest["parameter_schema"].items()
    }
    resolved.update(parameters or {})
    schema_errors = [
        name
        for name, value in resolved.items()
        if name not in manifest["parameter_schema"]
        or not _value_matches_schema(value, manifest["parameter_schema"][name])
    ]
    if schema_errors:
        return {"ok": False, "reason": "pilot parameters violate manifest", "parameters": schema_errors}
    result = _run_worker(
        "pilot",
        model_directory(),
        {"parameters": resolved, "seed": seed, "steps": max(1, min(int(steps), 50))},
        timeout_seconds,
    )
    passed = bool(result.get("ok"))
    report = {
        "generated_at": now_iso(),
        "model_id": record["model_id"],
        "model_revision": record["revision"],
        "code_hash": record["code_hash"],
        "parameters": resolved,
        "seed": seed,
        "steps": steps,
        "passed": passed,
        "result": result,
    }
    write_json(MODEL_PILOT_REPORT_PATH, report)
    record["pilot_passed"] = passed
    record["updated_at"] = now_iso()
    write_json(ACTIVE_MODEL_PATH, record)
    state = get_project_state()
    artifacts = dict(state.get("artifacts", {}))
    artifacts["model_pilot_passed"] = passed
    update_project_state(
        stage="PILOT_PASSED" if passed else "PILOT_FAILED",
        artifacts=artifacts,
    )
    _record_provenance(
        "MODEL_PILOT_RUN",
        {"model_id": record["model_id"], "revision": record["revision"], "passed": passed},
    )
    return report


def failure_context() -> dict[str, Any]:
    record = _active_record()
    build = read_json(MODEL_BUILD_REPORT_PATH, {}) if MODEL_BUILD_REPORT_PATH.exists() else None
    pilot = read_json(MODEL_PILOT_REPORT_PATH, {}) if MODEL_PILOT_REPORT_PATH.exists() else None
    files: dict[str, str] = {}
    for path in sorted(model_directory().joinpath("src").glob("*.py")):
        files[path.relative_to(model_directory()).as_posix()] = path.read_text(encoding="utf-8")[:16000]
    runtime_failures: list[dict[str, Any]] = []
    if TASKS_PATH.exists():
        tasks = read_json(TASKS_PATH)
        for instance in tasks.get("instances", []):
            if instance.get("status") != "FAILED":
                continue
            log_path = LOG_DIR / f"{instance['instance_id']}.log"
            runtime_failures.append(
                {
                    "instance_id": instance["instance_id"],
                    "model_parameters": instance.get("model_parameters"),
                    "seed": instance.get("seed"),
                    "failure": instance.get("failure"),
                    "log_tail": log_path.read_text(encoding="utf-8")[-12000:]
                    if log_path.exists()
                    else "",
                }
            )
    return {
        "model": record,
        "latest_build_report": build,
        "latest_pilot_report": pilot,
        "generated_source": files,
        "runtime_failures": runtime_failures[-3:],
        "active_runtime_anomalies": read_json(ANOMALIES_PATH, {"anomalies": []}).get(
            "anomalies", []
        )[-3:]
        if ANOMALIES_PATH.exists()
        else [],
        "recent_repairs": read_jsonl(REPAIR_TRACE_PATH)[-5:],
        "allowed_action": (
            "LLM may replace one generated file with apply_generated_model_patch, then rerun build checks "
            "and pilot. It may not edit the trusted backend."
        ),
        "repair_limit": MAX_REPAIRS,
        "semantic_change_requires_user_confirmation": True,
    }


def apply_model_patch(
    relative_path: str,
    content: str,
    expected_revision: int,
    rationale: str,
    semantic_change: bool,
    user_confirmed: bool,
) -> dict[str, Any]:
    record = _active_record()
    if record["revision"] != expected_revision:
        return {
            "ok": False,
            "stale_decision": True,
            "expected_revision": expected_revision,
            "current_revision": record["revision"],
        }
    if record["repair_count"] >= MAX_REPAIRS:
        return {"ok": False, "reason": "automatic model repair limit reached"}
    if semantic_change and not user_confirmed:
        return {
            "ok": False,
            "requires_user_confirmation": True,
            "reason": "patch changes scientific semantics rather than only repairing implementation",
        }
    relative = _safe_relative_path(relative_path)
    path = model_directory().joinpath(*relative.parts)
    previous = path.read_text(encoding="utf-8") if path.exists() else ""
    diff = "".join(
        unified_diff(
            previous.splitlines(keepends=True),
            content.splitlines(keepends=True),
            fromfile=f"a/{relative.as_posix()}",
            tofile=f"b/{relative.as_posix()}",
        )
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    record["revision"] += 1
    record["repair_count"] += 1
    record["code_hash"] = _model_hash(model_directory())
    record["build_passed"] = False
    record["pilot_passed"] = False
    record["updated_at"] = now_iso()
    write_json(ACTIVE_MODEL_PATH, record)
    repair = {
        "timestamp": now_iso(),
        "model_id": record["model_id"],
        "model_revision": record["revision"],
        "path": relative.as_posix(),
        "rationale": rationale,
        "semantic_change": semantic_change,
        "user_confirmed": user_confirmed,
        "diff": diff[-20000:],
        "code_hash": record["code_hash"],
    }
    append_jsonl(REPAIR_TRACE_PATH, repair)
    state = get_project_state()
    artifacts = dict(state.get("artifacts", {}))
    artifacts.update(
        {
            "model_build_passed": False,
            "model_pilot_passed": False,
            "config_valid": False,
            "tasks": False,
            "results": False,
            "analysis": False,
        }
    )
    update_project_state(
        stage="MODEL_REPAIRING",
        artifacts=artifacts,
        model_revision=record["revision"],
        model_code_hash=record["code_hash"],
        model_repair_count=record["repair_count"],
    )
    _record_provenance("MODEL_PATCH_APPLIED", repair)
    return {
        "ok": True,
        "model_revision": record["revision"],
        "repair_count": record["repair_count"],
        "code_hash": record["code_hash"],
        "next": "rerun generated model build checks, then pilot",
    }


def manifest_defaults() -> dict[str, Any]:
    manifest = read_json(model_directory() / "model_manifest.json")
    return {name: spec["default"] for name, spec in manifest["parameter_schema"].items()}


def validate_parameter_value(name: str, value: Any) -> bool:
    manifest = read_json(model_directory() / "model_manifest.json")
    return name in manifest["parameter_schema"] and _value_matches_schema(
        value, manifest["parameter_schema"][name]
    )

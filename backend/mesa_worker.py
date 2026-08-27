from __future__ import annotations

import argparse
import csv
import importlib
import json
import math
import sys
import traceback
from pathlib import Path
from typing import Any


RESULT_MARKER = "__ABMS_RESULT__"


def _emit(result: dict[str, Any]) -> None:
    print(RESULT_MARKER + json.dumps(_json_value(result), ensure_ascii=False))


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if hasattr(value, "item"):
        return _json_value(value.item())
    return str(value)


def _load(model_dir: Path) -> tuple[dict[str, Any], type]:
    import mesa

    manifest = json.loads((model_dir / "model_manifest.json").read_text(encoding="utf-8"))
    sys.path.insert(0, str(model_dir))
    entrypoint = manifest["entrypoint"]
    module = importlib.import_module(entrypoint["module"])
    model_class = getattr(module, entrypoint["class"])
    if not isinstance(model_class, type) or not issubclass(model_class, mesa.Model):
        raise TypeError("manifest entrypoint must resolve to a mesa.Model subclass")
    return manifest, model_class


def _defaults(manifest: dict[str, Any]) -> dict[str, Any]:
    return {
        name: specification["default"]
        for name, specification in manifest["parameter_schema"].items()
    }


def _instantiate(model_class: type, parameters: dict[str, Any], seed: int) -> Any:
    import mesa

    model = model_class(rng=seed, **parameters)
    if not isinstance(model, mesa.Model):
        raise TypeError("generated entrypoint did not create a mesa.Model")
    if not hasattr(model, "datacollector") or not isinstance(
        model.datacollector, mesa.DataCollector
    ):
        raise TypeError("generated model must own a mesa.DataCollector as model.datacollector")
    if not callable(getattr(model, "step", None)):
        raise TypeError("generated model must implement step()")
    return model


def _records(model: Any, required_metrics: list[str]) -> list[dict[str, Any]]:
    frame = model.datacollector.get_model_vars_dataframe()
    if frame.empty:
        raise ValueError("DataCollector produced no model-level rows")
    missing = sorted(set(required_metrics) - set(frame.columns))
    if missing:
        raise ValueError(f"DataCollector is missing required metrics: {missing}")
    records: list[dict[str, Any]] = []
    for index, row in frame.reset_index().iterrows():
        record = {str(key): _json_value(value) for key, value in row.to_dict().items()}
        record.setdefault("record_index", int(index))
        for name in required_metrics:
            value = record[name]
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise TypeError(f"required metric {name!r} must be numeric, got {type(value).__name__}")
            if not math.isfinite(float(value)):
                raise ValueError(f"required metric {name!r} is not finite")
        records.append(record)
    return records


def _run_steps(
    model_class: type,
    manifest: dict[str, Any],
    parameters: dict[str, Any],
    seed: int,
    max_steps: int,
) -> dict[str, Any]:
    required_metrics = [item["name"] for item in manifest["required_metrics"]]
    model = _instantiate(model_class, parameters, seed)
    executed = 0
    while bool(getattr(model, "running", True)) and executed < max_steps:
        model.step()
        executed += 1
    records = _records(model, required_metrics)
    final_metrics = {name: records[-1][name] for name in required_metrics}
    return {
        "executed_steps": executed,
        "model_steps": _json_value(getattr(model, "steps", executed)),
        "terminated_by_model": not bool(getattr(model, "running", True)),
        "agent_count": len(model.agents),
        "required_metrics": required_metrics,
        "records": records,
        "final_metrics": final_metrics,
    }


def contract(model_dir: Path) -> dict[str, Any]:
    import mesa

    manifest, model_class = _load(model_dir)
    parameters = _defaults(manifest)
    model = _instantiate(model_class, parameters, 1729)
    model.step()
    required_metrics = [item["name"] for item in manifest["required_metrics"]]
    records = _records(model, required_metrics)
    return {
        "ok": True,
        "engine": "mesa",
        "engine_version": mesa.__version__,
        "entrypoint": manifest["entrypoint"],
        "agent_count_after_one_step": len(model.agents),
        "metrics_after_one_step": {name: records[-1][name] for name in required_metrics},
    }


def pilot(model_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    manifest, model_class = _load(model_dir)
    parameters = payload.get("parameters", _defaults(manifest))
    seed = int(payload.get("seed", 1729))
    steps = max(1, min(int(payload.get("steps", 10)), 50))
    first = _run_steps(model_class, manifest, parameters, seed, steps)

    for module_name in list(sys.modules):
        if module_name == "src" or module_name.startswith("src."):
            del sys.modules[module_name]
    manifest_again, model_class_again = _load(model_dir)
    second = _run_steps(model_class_again, manifest_again, parameters, seed, steps)
    reproducible = first["records"] == second["records"]
    if not reproducible:
        raise ValueError("same seed and parameters did not reproduce identical model-level records")
    if first["agent_count"] < 1:
        raise ValueError("pilot model contains no agents")
    return {
        "ok": True,
        "reproducible": reproducible,
        "executed_steps": first["executed_steps"],
        "agent_count": first["agent_count"],
        "final_metrics": first["final_metrics"],
        "record_count": len(first["records"]),
    }


def run(model_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    manifest, model_class = _load(model_dir)
    parameters = payload["parameters"]
    seed = int(payload["seed"])
    max_steps = int(payload.get("max_steps", manifest["termination"]["default_max_steps"]))
    output_dir = Path(payload["output_dir"]).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    instance_id = str(payload["instance_id"])
    run_result = _run_steps(model_class, manifest, parameters, seed, max_steps)

    trajectory_path = output_dir / f"{instance_id}_trajectory.csv"
    summary_path = output_dir / f"{instance_id}_summary.json"
    records = run_result.pop("records")
    fieldnames: list[str] = []
    for record in records:
        for key in record:
            if key not in fieldnames:
                fieldnames.append(key)
    with trajectory_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)
    summary = {
        "instance_id": instance_id,
        "seed": seed,
        "parameters": parameters,
        **run_result,
        "model_id": manifest["model_id"],
        "model_code_hash": payload["model_code_hash"],
    }
    summary_path.write_text(
        json.dumps(_json_value(summary), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "ok": True,
        "summary": summary,
        "result_files": [str(trajectory_path), str(summary_path)],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("contract", "pilot", "run"))
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--payload", required=True)
    arguments = parser.parse_args()
    model_dir = Path(arguments.model_dir).resolve()
    payload = json.loads(Path(arguments.payload).read_text(encoding="utf-8"))
    try:
        if arguments.command == "contract":
            result = contract(model_dir)
        elif arguments.command == "pilot":
            result = pilot(model_dir, payload)
        else:
            result = run(model_dir, payload)
    except Exception as error:  # worker must return structured diagnostics to the orchestrator
        category = {
            "contract": "IMPORT_OR_CONTRACT_ERROR",
            "pilot": "PILOT_ERROR",
            "run": "RUNTIME_ERROR",
        }[arguments.command]
        result = {
            "ok": False,
            "category": category,
            "error_type": type(error).__name__,
            "message": str(error),
            "traceback": traceback.format_exc()[-16000:],
        }
    _emit(result)
    raise SystemExit(0 if result.get("ok") else 1)


if __name__ == "__main__":
    main()


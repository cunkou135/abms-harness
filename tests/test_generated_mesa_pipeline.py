from __future__ import annotations

import json
from pathlib import Path

from backend.model_development import (
    _run_worker,
    _static_check,
    validate_manifest_document,
)
from backend.preparation import build_mesa_tasks, validate_mesa_experiment_config


FIXTURE = Path(__file__).parent / "fixtures" / "mesa_counter_model"


def _manifest() -> dict:
    return json.loads((FIXTURE / "model_manifest.json").read_text(encoding="utf-8"))


def _active() -> dict:
    return {
        "model_id": "counter_fixture",
        "revision": 7,
        "code_hash": "fixture-code-hash",
        "build_passed": True,
        "pilot_passed": True,
    }


def _config() -> dict:
    return {
        "schema_version": 2,
        "model": {
            "model_id": "counter_fixture",
            "engine": "mesa",
            "engine_version": "3.5.1",
            "code_hash": "fixture-code-hash",
        },
        "base_parameters": {"population_size": 5, "increment": 1.0},
        "runtime": {"max_steps": 5, "timeout_seconds": 30},
        "data_recording": {"required_metrics": ["mean_value"]},
        "experiment_organization": {
            "parameter_sweep": [
                {"parameter": "increment", "values": [0.5, 1.0]}
            ],
            "repetitions": 2,
            "seeds": [101, 102],
            "max_retries": 2,
            "task_groups": [
                {
                    "group_id": "low",
                    "selector": {"increment": 0.5},
                    "depends_on": [],
                },
                {
                    "group_id": "high",
                    "selector": {"increment": 1.0},
                    "depends_on": ["low"],
                },
            ],
        },
        "analysis": {"primary_metric": "mean_value", "primary_parameter": "increment"},
        "result_delivery": {"required_outputs": ["trajectory_csv", "summary_json"]},
    }


def test_manifest_static_contract_and_pilot() -> None:
    assert validate_manifest_document(_manifest())["valid"]
    assert _static_check(FIXTURE)["passed"]
    assert _run_worker("contract", FIXTURE)["ok"]
    pilot = _run_worker(
        "pilot",
        FIXTURE,
        {"parameters": {"population_size": 5, "increment": 1.0}, "seed": 77, "steps": 5},
    )
    assert pilot["ok"]
    assert pilot["reproducible"]


def test_config_expands_code_hash_bound_tasks() -> None:
    validation = validate_mesa_experiment_config(_config(), _manifest(), _active())
    assert validation["valid"], validation
    tasks = build_mesa_tasks(_config(), _manifest(), _active())
    assert len(tasks["instances"]) == 4
    assert tasks["model_code_hash"] == "fixture-code-hash"
    assert tasks["instances"][0]["model_parameters"]["increment"] == 0.5
    assert tasks["task_groups"]["high"]["depends_on"] == ["low"]


def test_worker_writes_real_mesa_results(tmp_path: Path) -> None:
    result = _run_worker(
        "run",
        FIXTURE,
        {
            "instance_id": "run_fixture",
            "parameters": {"population_size": 4, "increment": 0.5},
            "seed": 99,
            "max_steps": 4,
            "model_code_hash": "fixture-code-hash",
            "output_dir": str(tmp_path),
        },
    )
    assert result["ok"], result
    summary = json.loads((tmp_path / "run_fixture_summary.json").read_text(encoding="utf-8"))
    assert summary["model_code_hash"] == "fixture-code-hash"
    assert summary["executed_steps"] == 4
    assert summary["final_metrics"]["mean_value"] > 2
    assert (tmp_path / "run_fixture_trajectory.csv").exists()

from __future__ import annotations

import json
from pathlib import Path

from backend.service import ABMSProjectService
from backend.storage import ACTIVE_MODEL_PATH, get_project_state, read_json


ROOT = Path(__file__).resolve().parent
FIXTURE = ROOT / "fixture_model"


def main() -> None:
    service = ABMSProjectService()
    odde = {
        "version": "1.0",
        "experiment_goal": "Exercise an Agent-generated Mesa model pipeline.",
        "scenario_environment": {"kind": "nonspatial counter fixture"},
        "agent_types": [
            {
                "name": "counter_agent",
                "quantity": 5,
                "state_variables": [{"name": "value", "type": "float"}],
                "behaviors": [{"name": "increment", "rule": "increase value each step"}],
                "interactions": [{"type": "none", "scope": "self"}],
            }
        ],
        "main_process": {"steps": ["initialize", "increment", "collect"]},
        "experiment_parameters": {"swept": ["increment"]},
        "experiment_organization": {"repetitions": 2},
        "termination_conditions": {"primary": "maximum steps"},
        "observation_metrics": ["mean_value", "agent_count"],
        "result_requirements": {"required_outputs": ["trajectory_csv", "summary_json"]},
    }
    assert service.save_odde(odde)["validation"]["valid"]
    assert service.record_scientific_review("odde", {"notes": "fixture"}, True)["ok"]
    assert service.parse_agent_requirements()["ok"]
    definition = {
        "agent_type": "counter_agent",
        "state_variables": odde["agent_types"][0]["state_variables"],
        "behaviors": odde["agent_types"][0]["behaviors"],
        "interactions": odde["agent_types"][0]["interactions"],
        "parameters": {"increment": 1.0},
        "rules": [{"condition": "every step", "action": "value += increment"}],
    }
    assert service.save_agent_definition(
        "counter_agent", "rule-based", definition, False
    )["all_agent_definitions_ready"]
    assert service.record_scientific_review(
        "metric_formulas",
        {"metrics": [{"name": "mean_value", "formula": "sum(value) / agent_count"}]},
        True,
    )["ok"]
    assert service.record_scientific_review(
        "behavior_rules",
        {
            "rules": [
                {
                    "agent_type": "counter_agent",
                    "rule": "each activated agent adds increment to value",
                }
            ]
        },
        True,
    )["ok"]

    manifest = json.loads((FIXTURE / "model_manifest.json").read_text(encoding="utf-8"))
    created = service.create_generated_model(
        manifest,
        {
            "agent_classes": ["CounterAgent"],
            "model_class": "SimulationModel",
            "metrics": ["mean_value"],
            "tests": ["import", "initialization", "step", "metrics", "reproducibility"],
        },
    )
    assert created["ok"], created
    generated_files = [
        path
        for path in FIXTURE.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.suffix in {".py", ".json", ".md", ".txt"}
        and path.name not in {"model_manifest.json"}
    ]
    for path in generated_files:
        relative = path.relative_to(FIXTURE).as_posix()
        content = path.read_text(encoding="utf-8")
        if relative == "src/model.py":
            content += "\nthis is a syntax error\n"
        result = service.write_generated_model_file(relative, content, "integration fixture")
        assert result["ok"], result

    failed_build = service.run_generated_model_checks(60)
    assert not failed_build["passed"]
    context = service.get_generated_model_failure_context()
    assert context["latest_build_report"]["static"]["errors"]
    record = read_json(ACTIVE_MODEL_PATH)
    repaired = service.apply_generated_model_patch(
        "src/model.py",
        (FIXTURE / "src" / "model.py").read_text(encoding="utf-8"),
        record["revision"],
        "Remove an accidental non-Python line reported by the syntax gate.",
        False,
        False,
    )
    assert repaired["ok"], repaired
    build = service.run_generated_model_checks(60)
    assert build["passed"], build
    pilot = service.run_generated_model_pilot(
        {"population_size": 4, "increment": 0.5}, 77, 5, 60
    )
    assert pilot["passed"], pilot
    assert service.record_scientific_review(
        "pilot_results", {"notes": "infrastructure fixture pilot"}, True
    )["ok"]

    active = read_json(ACTIVE_MODEL_PATH)
    config = {
        "schema_version": 2,
        "model": {
            "model_id": active["model_id"],
            "engine": "mesa",
            "engine_version": "3.5.1",
            "code_hash": active["code_hash"],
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
    saved_config = service.save_experiment_config(config)
    assert saved_config["validation"]["valid"], saved_config
    tasks = service.build_experiment_tasks()
    assert tasks["ok"] and tasks["instance_count"] == 4, tasks

    for _ in range(20):
        runtime = service.get_runtime_state()
        if runtime["all_completed"]:
            break
        executable = service.list_executable_instances()["executable_instances"]
        assert executable
        selected = executable[0]
        action = selected["legal_actions"][0]
        controlled = service.control_instance(
            selected["instance_id"], action, selected["revision"]
        )
        assert controlled["ok"], controlled
        verification = service.verify_last_control(selected["instance_id"])
        assert verification["verified"], verification
    assert service.get_runtime_state()["all_completed"]
    analysis = service.analyze_results()
    assert analysis["ok"] and analysis["run_count"] == 4, analysis
    narrative = service.save_analysis_narrative(
        "The generated Mesa counter fixture completed four code-hash-consistent runs. "
        "The reported mean_value statistics come from DataCollector output and are used only "
        "to verify the infrastructure, not as a scientific finding."
    )
    assert narrative["project_complete"]
    assert get_project_state()["stage"] == "COMPLETE"
    print("FULL_PIPELINE_OK")


if __name__ == "__main__":
    main()

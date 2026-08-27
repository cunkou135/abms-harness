from __future__ import annotations

import hashlib
import itertools
import re
from copy import deepcopy
from typing import Any

from .storage import now_iso


ODDE_REQUIRED_FIELDS = (
    "version",
    "experiment_goal",
    "scenario_environment",
    "agent_types",
    "main_process",
    "experiment_parameters",
    "experiment_organization",
    "termination_conditions",
    "observation_metrics",
    "result_requirements",
)
AGENT_REQUIRED_FIELDS = (
    "agent_type",
    "state_variables",
    "behaviors",
    "interactions",
    "parameters",
)


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", value.strip()).strip("_").lower()
    digest = hashlib.sha1(value.encode("utf-8")).hexdigest()[:8]
    return f"{slug or 'agent'}_{digest}"


def _missing_nonempty(mapping: dict[str, Any], fields: tuple[str, ...]) -> list[str]:
    return [field for field in fields if field not in mapping or mapping[field] in (None, "", [], {})]


def validate_odde_document(odde: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    missing = _missing_nonempty(odde, ODDE_REQUIRED_FIELDS)
    if missing:
        errors.append(f"missing required ODD-E fields: {missing}")
    agent_types = odde.get("agent_types", [])
    if not isinstance(agent_types, list) or not agent_types:
        errors.append("agent_types must be a non-empty list")
    else:
        names: list[str] = []
        for index, agent in enumerate(agent_types):
            if not isinstance(agent, dict):
                errors.append(f"agent_types[{index}] must be an object")
                continue
            agent_missing = _missing_nonempty(
                agent,
                ("name", "quantity", "state_variables", "behaviors", "interactions"),
            )
            if agent_missing:
                errors.append(f"agent_types[{index}] missing fields: {agent_missing}")
            quantity = agent.get("quantity")
            if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
                errors.append(f"agent_types[{index}].quantity must be a positive integer")
            name = agent.get("name")
            if isinstance(name, str):
                names.append(name)
        if len(names) != len(set(names)):
            errors.append("agent type names must be unique")
    if len(odde.get("observation_metrics", [])) < 2:
        warnings.append("fewer than two observation metrics may make comparison weak")
    if not odde.get("experiment_parameters"):
        errors.append("experiment_parameters must describe at least one variable or fixed parameter")
    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "checked_at": now_iso(),
    }


def derive_agent_requirements(odde: dict[str, Any]) -> dict[str, Any]:
    validation = validate_odde_document(odde)
    if not validation["valid"]:
        raise ValueError("ODD-E is not valid; fix it before parsing agent requirements")
    requirements = [
        {
            "agent_type": agent["name"],
            "quantity": agent["quantity"],
            "required_state_variables": deepcopy(agent["state_variables"]),
            "required_behaviors": deepcopy(agent["behaviors"]),
            "required_interactions": deepcopy(agent["interactions"]),
            "generation_mode": None,
        }
        for agent in odde["agent_types"]
    ]
    return {
        "source": "workspace/odde.json",
        "requirements": requirements,
        "generated_at": now_iso(),
    }


def validate_agent_definition(
    definition: dict[str, Any],
    requirement: dict[str, Any],
    generation_mode: str,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    if generation_mode not in {"rule-based", "llm"}:
        errors.append("generation_mode must be 'rule-based' or 'llm'")
    missing = _missing_nonempty(definition, AGENT_REQUIRED_FIELDS)
    if missing:
        errors.append(f"agent definition missing fields: {missing}")
    if definition.get("agent_type") != requirement.get("agent_type"):
        errors.append("definition agent_type does not match the ODD-E-derived requirement")
    if generation_mode == "rule-based" and not definition.get("rules"):
        errors.append("rule-based definitions must include structured rules")
    if generation_mode == "llm" and not definition.get("policy_prompt"):
        errors.append("llm definitions must include a policy_prompt derived from ODD-E")
    return {"valid": not errors, "errors": errors, "warnings": warnings}


def _matches_selector(parameters: dict[str, Any], selector: dict[str, Any]) -> bool:
    return all(parameters.get(key) == value for key, value in selector.items())


def _manifest_value_valid(value: Any, specification: dict[str, Any]) -> bool:
    value_type = specification.get("type")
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
        if "minimum" in specification and value < specification["minimum"]:
            return False
        if "maximum" in specification and value > specification["maximum"]:
            return False
    return "enum" not in specification or value in specification["enum"]


def _dependency_errors(groups: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    group_ids = [group.get("group_id") for group in groups if isinstance(group, dict)]
    if None in group_ids or len(group_ids) != len(set(group_ids)):
        return ["task group ids must be present and unique"]
    graph: dict[str, list[str]] = {}
    for group in groups:
        group_id = group["group_id"]
        dependencies = group.get("depends_on", [])
        if not isinstance(group.get("selector"), dict):
            errors.append(f"task group {group_id!r} requires a selector object")
        if not isinstance(dependencies, list):
            errors.append(f"task group {group_id!r}.depends_on must be a list")
            dependencies = []
        for dependency in dependencies:
            if dependency not in group_ids:
                errors.append(f"task group {group_id!r} has unknown dependency {dependency!r}")
            if dependency == group_id:
                errors.append(f"task group {group_id!r} cannot depend on itself")
        graph[group_id] = dependencies
    visiting: set[str] = set()
    visited: set[str] = set()

    def has_cycle(group_id: str) -> bool:
        if group_id in visiting:
            return True
        if group_id in visited:
            return False
        visiting.add(group_id)
        cyclic = any(has_cycle(dependency) for dependency in graph.get(group_id, []))
        visiting.remove(group_id)
        visited.add(group_id)
        return cyclic

    if any(has_cycle(group_id) for group_id in graph):
        errors.append("task group dependencies must be acyclic")
    return errors


def validate_mesa_experiment_config(
    config: dict[str, Any],
    manifest: dict[str, Any],
    active_model: dict[str, Any],
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    required_sections = (
        "schema_version",
        "model",
        "base_parameters",
        "runtime",
        "data_recording",
        "experiment_organization",
        "analysis",
        "result_delivery",
    )
    missing = _missing_nonempty(config, required_sections)
    if missing:
        errors.append(f"missing Mesa experiment config sections: {missing}")
    if config.get("schema_version") != 2:
        errors.append("schema_version must be 2")

    model = config.get("model", {})
    if model.get("model_id") != active_model.get("model_id"):
        errors.append("config model_id does not match the active generated model")
    if model.get("engine") != "mesa" or model.get("engine_version") != "3.5.1":
        errors.append("config must select mesa engine version 3.5.1")
    if model.get("code_hash") != active_model.get("code_hash"):
        errors.append("config code_hash is stale or does not match the active generated model")

    parameter_schema = manifest.get("parameter_schema", {})
    base_parameters = config.get("base_parameters", {})
    if not isinstance(base_parameters, dict):
        errors.append("base_parameters must be an object")
        base_parameters = {}
    unknown = sorted(set(base_parameters) - set(parameter_schema))
    if unknown:
        errors.append(f"base_parameters contain names absent from model manifest: {unknown}")
    for name, specification in parameter_schema.items():
        if name not in base_parameters:
            errors.append(f"base_parameters missing manifest parameter {name!r}")
        elif not _manifest_value_valid(base_parameters[name], specification):
            errors.append(f"base parameter {name!r} violates the generated model manifest")

    runtime = config.get("runtime", {})
    max_steps = runtime.get("max_steps")
    timeout_seconds = runtime.get("timeout_seconds")
    if not isinstance(max_steps, int) or isinstance(max_steps, bool) or max_steps < 1:
        errors.append("runtime.max_steps must be a positive integer")
    if (
        not isinstance(timeout_seconds, int)
        or isinstance(timeout_seconds, bool)
        or not 5 <= timeout_seconds <= 3600
    ):
        errors.append("runtime.timeout_seconds must be an integer in [5, 3600]")
    max_steps_parameter = runtime.get("max_steps_parameter")
    if max_steps_parameter is not None and max_steps_parameter not in parameter_schema:
        errors.append("runtime.max_steps_parameter must name a generated model parameter")

    required_metric_names = {item["name"] for item in manifest.get("required_metrics", [])}
    recorded = config.get("data_recording", {}).get("required_metrics", [])
    if not isinstance(recorded, list) or not recorded:
        errors.append("data_recording.required_metrics must be a non-empty list")
    elif set(recorded) != required_metric_names:
        errors.append(
            "data_recording.required_metrics must exactly match generated model manifest metrics; "
            f"manifest={sorted(required_metric_names)}, config={sorted(recorded)}"
        )

    organization = config.get("experiment_organization", {})
    factors = organization.get("parameter_sweep", [])
    repetitions = organization.get("repetitions")
    seeds = organization.get("seeds", [])
    max_retries = organization.get("max_retries")
    groups = organization.get("task_groups", [])
    if not isinstance(factors, list) or not factors:
        errors.append("experiment_organization.parameter_sweep must contain at least one factor")
        factors = []
    factor_names: list[str] = []
    for index, factor in enumerate(factors):
        if not isinstance(factor, dict):
            errors.append(f"parameter_sweep[{index}] must be an object")
            continue
        parameter = factor.get("parameter")
        values = factor.get("values")
        if parameter not in parameter_schema:
            errors.append(f"sweep parameter {parameter!r} is absent from generated model manifest")
            continue
        if parameter in factor_names:
            errors.append(f"duplicate sweep parameter {parameter!r}")
        factor_names.append(parameter)
        if not isinstance(values, list) or len(values) < 2:
            errors.append(f"sweep parameter {parameter!r} requires at least two values")
        elif any(not _manifest_value_valid(value, parameter_schema[parameter]) for value in values):
            errors.append(f"one or more sweep values for {parameter!r} violate its manifest schema")
    if not isinstance(repetitions, int) or isinstance(repetitions, bool) or repetitions < 1:
        errors.append("experiment_organization.repetitions must be a positive integer")
    if not isinstance(seeds, list) or not all(isinstance(seed, int) for seed in seeds):
        errors.append("experiment_organization.seeds must be an integer list")
    elif isinstance(repetitions, int) and len(seeds) < repetitions:
        errors.append("seeds must contain at least repetitions values")
    if (
        not isinstance(max_retries, int)
        or isinstance(max_retries, bool)
        or not 1 <= max_retries <= 5
    ):
        errors.append("experiment_organization.max_retries must be in [1, 5]")
    if not isinstance(groups, list) or not groups:
        errors.append("experiment_organization.task_groups must contain at least one group")
        groups = []
    else:
        errors.extend(_dependency_errors(groups))

    analysis = config.get("analysis", {})
    if analysis.get("primary_metric") not in required_metric_names:
        errors.append("analysis.primary_metric must name a generated required metric")
    if analysis.get("primary_parameter") not in factor_names:
        errors.append("analysis.primary_parameter must name a swept generated model parameter")
    required_outputs = set(config.get("result_delivery", {}).get("required_outputs", []))
    if not {"trajectory_csv", "summary_json"}.issubset(required_outputs):
        errors.append("result_delivery.required_outputs must include trajectory_csv and summary_json")

    estimated_instances = 0
    if factors and isinstance(repetitions, int) and repetitions > 0:
        estimated_instances = repetitions
        for factor in factors:
            estimated_instances *= len(factor.get("values", []))
    if estimated_instances > 256:
        warnings.append("more than 256 runs require explicit user confirmation before task construction")
    if not errors:
        try:
            build_mesa_tasks(config, manifest, active_model)
        except ValueError as error:
            errors.append(f"task expansion check failed: {error}")
    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "estimated_instances": estimated_instances,
        "checked_at": now_iso(),
        "engine": "mesa",
        "engine_version": "3.5.1",
    }


def build_mesa_tasks(
    config: dict[str, Any],
    manifest: dict[str, Any],
    active_model: dict[str, Any],
) -> dict[str, Any]:
    organization = config["experiment_organization"]
    factors = organization["parameter_sweep"]
    repetitions = organization["repetitions"]
    seeds = organization["seeds"]
    groups = organization["task_groups"]
    factor_names = [factor["parameter"] for factor in factors]
    combinations = [
        dict(zip(factor_names, values, strict=True))
        for values in itertools.product(*(factor["values"] for factor in factors))
    ]
    instances: list[dict[str, Any]] = []
    sequence = 1
    for sweep_values in combinations:
        matching = [group for group in groups if _matches_selector(sweep_values, group["selector"])]
        if len(matching) != 1:
            raise ValueError(
                f"sweep combination {sweep_values} must match exactly one task group; "
                f"matched={[group.get('group_id') for group in matching]}"
            )
        group = matching[0]
        for repetition in range(repetitions):
            model_parameters = deepcopy(config["base_parameters"])
            model_parameters.update(sweep_values)
            max_steps_parameter = config["runtime"].get("max_steps_parameter")
            max_steps = (
                int(model_parameters[max_steps_parameter])
                if max_steps_parameter
                else int(config["runtime"]["max_steps"])
            )
            instances.append(
                {
                    "instance_id": f"run_{sequence:03d}",
                    "task_group": group["group_id"],
                    "sweep_values": deepcopy(sweep_values),
                    "parameters": deepcopy(sweep_values),
                    "model_parameters": model_parameters,
                    "seed": seeds[repetition],
                    "max_steps": max_steps,
                    "model_id": active_model["model_id"],
                    "model_revision": active_model["revision"],
                    "model_code_hash": active_model["code_hash"],
                    "execution_phase": "CREATED",
                    "status": "CREATED",
                    "progress": 0.0,
                    "current_step": 0,
                    "last_control_result": None,
                    "last_control": None,
                    "failure": None,
                    "result_generated": False,
                    "result_files": [],
                    "attempts": 0,
                    "recovery_count": 0,
                    "max_retries": organization["max_retries"],
                    "revision": 1,
                    "updated_at": now_iso(),
                }
            )
            sequence += 1
    task_groups = {
        group["group_id"]: {
            "group_id": group["group_id"],
            "description": group.get("description", ""),
            "selector": deepcopy(group["selector"]),
            "depends_on": list(group.get("depends_on", [])),
            "status": "PENDING",
        }
        for group in groups
    }
    return {
        "schema_version": 2,
        "generated_at": now_iso(),
        "engine": "mesa",
        "engine_version": "3.5.1",
        "model_id": active_model["model_id"],
        "model_revision": active_model["revision"],
        "model_code_hash": active_model["code_hash"],
        "required_metrics": [item["name"] for item in manifest["required_metrics"]],
        "analysis": deepcopy(config["analysis"]),
        "task_groups": task_groups,
        "instances": instances,
    }

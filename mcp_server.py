from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from backend.service import ABMSProjectService


service = ABMSProjectService()
mcp = MCPServer(
    "ABMS Experiment Prototype",
    version="1.0.0",
    instructions=(
        "This server stores experiment artifacts, enforces hard constraints, validates LLM-generated Mesa 3.5.1 "
        "model projects, executes them in bounded subprocesses, and reports unified state. The calling Orchestrator "
        "must generate domain code and make semantic, scheduling, and repair decisions. Normal development and runs "
        "continue automatically except for four human scientific reviews: ODD-E, metric formulas, key behavior rules, "
        "and pilot results."
    ),
)


@mcp.tool()
def get_project_state() -> dict[str, Any]:
    """Read the authoritative project phase, artifact gates, active anomaly, and runtime summary."""
    return service.get_project_state()


@mcp.tool()
def read_scenario() -> dict[str, Any]:
    """Read the intentionally coarse scenario input that must be refined through LLM reasoning and user interaction."""
    return service.read_scenario()


@mcp.tool()
def read_project_artifact(artifact: str) -> dict[str, Any]:
    """Read one generated artifact: odde, agent_requirements, experiment_config, config_validation, tasks, anomalies, or experiment_results."""
    return service.read_project_artifact(artifact)


@mcp.tool()
def save_odde(odde: dict[str, Any]) -> dict[str, Any]:
    """Save an LLM-produced ODD-E document and return structural completeness errors without inventing missing semantics."""
    return service.save_odde(odde)


@mcp.tool()
def validate_odde() -> dict[str, Any]:
    """Validate the saved ODD-E structure, agent descriptions, metrics, and experiment parameters."""
    return service.validate_odde()


@mcp.tool()
def parse_agent_requirements() -> dict[str, Any]:
    """Derive simulation-agent requirements deterministically from the current valid ODD-E."""
    return service.parse_agent_requirements()


@mcp.tool()
def save_agent_definition(
    agent_type: str,
    generation_mode: str,
    definition: dict[str, Any],
    user_confirmed_mode: bool = False,
) -> dict[str, Any]:
    """Save an Orchestrator-generated agent definition; its mode/rules are approved at the behavior review gate."""
    return service.save_agent_definition(
        agent_type,
        generation_mode,
        definition,
        user_confirmed_mode,
    )


@mcp.tool()
def list_agent_definitions() -> dict[str, Any]:
    """List saved agent definitions, their generation modes, provenance, and validation results."""
    return service.list_agent_definitions()


@mcp.tool()
def get_scientific_review_status() -> dict[str, Any]:
    """Read the four ordered, version-bound human scientific review checkpoints and the next required review."""
    return service.get_scientific_review_status()


@mcp.tool()
def record_scientific_review(
    checkpoint: str,
    review_content: dict[str, Any],
    user_confirmed: bool = False,
) -> dict[str, Any]:
    """Record user approval for odde, metric_formulas, behavior_rules, or pilot_results after showing the subject."""
    return service.record_scientific_review(
        checkpoint,
        review_content,
        user_confirmed,
    )


@mcp.tool()
def get_engine_capabilities() -> dict[str, Any]:
    """Inspect installed simulation kernels and the exact generated-model execution contract."""
    return service.get_engine_capabilities()


@mcp.tool()
def create_generated_model(
    manifest: dict[str, Any],
    implementation_plan: dict[str, Any],
) -> dict[str, Any]:
    """Create an isolated Mesa model scaffold from an LLM-produced manifest and implementation plan."""
    return service.create_generated_model(manifest, implementation_plan)


@mcp.tool()
def write_generated_model_file(
    relative_path: str,
    content: str,
    purpose: str,
) -> dict[str, Any]:
    """Write one LLM-generated source, test, traceability, or documentation file inside the active model only."""
    return service.write_generated_model_file(relative_path, content, purpose)


@mcp.tool()
def list_generated_model_files() -> dict[str, Any]:
    """List active generated-model files with sizes and hashes."""
    return service.list_generated_model_files()


@mcp.tool()
def read_generated_model_file(relative_path: str) -> dict[str, Any]:
    """Read one active generated-model file for bounded diagnosis or review."""
    return service.read_generated_model_file(relative_path)


@mcp.tool()
def validate_generated_model_manifest() -> dict[str, Any]:
    """Validate Mesa version, entrypoint, parameter schema, metrics, and termination contract."""
    return service.validate_generated_model_manifest()


@mcp.tool()
def validate_generated_model_traceability() -> dict[str, Any]:
    """Verify ODD-E-to-code mappings reference real generated symbols and generated tests."""
    return service.validate_generated_model_traceability()


@mcp.tool()
def run_generated_model_checks(timeout_seconds: int = 60) -> dict[str, Any]:
    """Run AST policy, syntax, import contract, traceability, and generated pytest gates."""
    return service.run_generated_model_checks(timeout_seconds)


@mcp.tool()
def run_generated_model_pilot(
    parameters: dict[str, Any] | None = None,
    seed: int = 1729,
    steps: int = 10,
    timeout_seconds: int = 60,
) -> dict[str, Any]:
    """Run a bounded Mesa pilot twice and require agents, metrics, finite values, and seed reproducibility."""
    return service.run_generated_model_pilot(parameters, seed, steps, timeout_seconds)


@mcp.tool()
def get_generated_model_failure_context() -> dict[str, Any]:
    """Return bounded build, test, pilot, runtime, source, and repair evidence for LLM diagnosis."""
    return service.get_generated_model_failure_context()


@mcp.tool()
def apply_generated_model_patch(
    relative_path: str,
    content: str,
    expected_revision: int,
    rationale: str,
    semantic_change: bool = False,
    user_confirmed: bool = False,
) -> dict[str, Any]:
    """Apply one auditable LLM patch to generated code; semantic changes require real user confirmation."""
    return service.apply_generated_model_patch(
        relative_path,
        content,
        expected_revision,
        rationale,
        semantic_change,
        user_confirmed,
    )


@mcp.tool()
def save_experiment_config(config: dict[str, Any]) -> dict[str, Any]:
    """Save an LLM-generated five-section experiment config and immediately run deterministic validation."""
    return service.save_experiment_config(config)


@mcp.tool()
def validate_experiment_config() -> dict[str, Any]:
    """Check field completeness, value legality, cross-section consistency, task dependency coverage, and runtime handoff."""
    return service.validate_experiment_config()


@mcp.tool()
def build_experiment_tasks(user_confirmed_large_run: bool = False) -> dict[str, Any]:
    """Expand the valid Mesa config into code-hash-bound run instances; more than 256 require confirmation."""
    return service.build_experiment_tasks(user_confirmed_large_run)


@mcp.tool()
def get_runtime_state() -> dict[str, Any]:
    """Read unified task and instance state rather than relying on raw simulation-process output."""
    return service.get_runtime_state()


@mcp.tool()
def list_executable_instances() -> dict[str, Any]:
    """Compute instances and legal actions allowed now by status transitions and task dependencies."""
    return service.list_executable_instances()


@mcp.tool()
def control_instance(
    instance_id: str,
    action: str,
    expected_revision: int,
) -> dict[str, Any]:
    """Preflight the latest revision, then initialize/start/run/pause/resume/stop/retry one instance; stale decisions are cancelled."""
    return service.control_instance(instance_id, action, expected_revision)


@mcp.tool()
def verify_last_control(instance_id: str) -> dict[str, Any]:
    """Verify a control action from new unified state, progress movement, termination, and required result files."""
    return service.verify_last_control(instance_id)


@mcp.tool()
def read_run_events(instance_id: str | None = None, limit: int = 20) -> dict[str, Any]:
    """Read bounded recent normalized runtime events for one instance or the whole experiment."""
    return service.read_run_events(instance_id, limit)


@mcp.tool()
def detect_anomalies() -> dict[str, Any]:
    """Detect bounded state, stall, interruption, control-result, and missing-result anomalies from actual evidence."""
    return service.detect_anomalies()


@mcp.tool()
def get_anomaly_context(instance_id: str) -> dict[str, Any]:
    """Build a local evidence context with state/event history, logs, dependencies, impacts, files, and legal recovery options."""
    return service.get_anomaly_context(instance_id)


@mcp.tool()
def apply_recovery_action(
    instance_id: str,
    recovery_action: str,
    expected_revision: int,
    rationale: str,
    user_confirmed: bool = False,
) -> dict[str, Any]:
    """Apply one Orchestrator-selected legal recovery; scope/completeness changes require explicit user confirmation."""
    return service.apply_recovery_action(
        instance_id,
        recovery_action,
        expected_revision,
        rationale,
        user_confirmed,
    )


@mcp.tool()
def verify_recovery(instance_id: str) -> dict[str, Any]:
    """Verify that abnormal state disappeared, progress resumed, and required results remain attainable before normal scheduling."""
    return service.verify_recovery(instance_id)


@mcp.tool()
def analyze_results() -> dict[str, Any]:
    """Check result completeness, aggregate actual runs, calculate statistics, and generate a basic comparison plot."""
    return service.analyze_results()


@mcp.tool()
def save_analysis_narrative(markdown: str) -> dict[str, Any]:
    """Save an LLM-written evidence-bounded interpretation after deterministic analysis has produced actual statistics."""
    return service.save_analysis_narrative(markdown)


@mcp.tool()
def reset_demo_project(confirm: bool = False) -> dict[str, Any]:
    """Reset only generated artifacts for a new demonstration; never call without a direct user reset request."""
    return service.reset_demo_project(confirm)


if __name__ == "__main__":
    mcp.run(transport="stdio")

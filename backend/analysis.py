from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean, pstdev
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from .runtime_control import load_tasks
from .storage import (
    PROJECT_ROOT,
    RESULTS_CSV_PATH,
    RESULTS_PLOT_PATH,
    RESULTS_SUMMARY_PATH,
    now_iso,
    read_json,
    write_json,
)


def analyze_completed_results() -> dict[str, Any]:
    tasks = load_tasks()
    unfinished = [
        instance["instance_id"]
        for instance in tasks["instances"]
        if instance["status"] != "COMPLETED"
    ]
    if unfinished:
        return {
            "ok": False,
            "reason": "all Mesa run instances must be COMPLETED before analysis",
            "unfinished_instances": unfinished,
        }

    rows: list[dict[str, Any]] = []
    missing_files: list[str] = []
    required_metrics = tasks.get("required_metrics", [])
    for instance in tasks["instances"]:
        summary_relative = next(
            (path for path in instance["result_files"] if path.endswith("_summary.json")),
            None,
        )
        trajectory_relative = next(
            (path for path in instance["result_files"] if path.endswith("_trajectory.csv")),
            None,
        )
        if not summary_relative or not trajectory_relative:
            missing_files.append(f"{instance['instance_id']}: result paths not registered")
            continue
        summary_path = PROJECT_ROOT / Path(summary_relative)
        trajectory_path = PROJECT_ROOT / Path(trajectory_relative)
        if not summary_path.exists() or not trajectory_path.exists():
            missing_files.extend(
                str(path.relative_to(PROJECT_ROOT)).replace("\\", "/")
                for path in (summary_path, trajectory_path)
                if not path.exists()
            )
            continue
        summary = read_json(summary_path)
        if summary.get("model_code_hash") != tasks.get("model_code_hash"):
            missing_files.append(
                f"{instance['instance_id']}: result code hash does not match task code hash"
            )
            continue
        final_metrics = summary.get("final_metrics", {})
        absent_metrics = sorted(set(required_metrics) - set(final_metrics))
        if absent_metrics:
            missing_files.append(
                f"{instance['instance_id']}: required metrics absent {absent_metrics}"
            )
            continue
        rows.append(
            {
                "instance_id": instance["instance_id"],
                "task_group": instance["task_group"],
                **instance.get("sweep_values", {}),
                "seed": instance["seed"],
                "executed_steps": summary["executed_steps"],
                "agent_count": summary["agent_count"],
                **final_metrics,
            }
        )
    if missing_files:
        return {
            "ok": False,
            "reason": "Mesa result completeness or provenance check failed",
            "missing_or_invalid": missing_files,
        }

    analysis = tasks["analysis"]
    primary_parameter = analysis["primary_parameter"]
    primary_metric = analysis["primary_metric"]
    parameter_columns = sorted(
        set().union(*(instance.get("sweep_values", {}).keys() for instance in tasks["instances"]))
    )
    metric_columns = list(required_metrics)
    fieldnames = [
        "instance_id",
        "task_group",
        *parameter_columns,
        "seed",
        "executed_steps",
        "agent_count",
        *metric_columns,
    ]
    with RESULTS_CSV_PATH.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    grouped: dict[str, list[float]] = defaultdict(list)
    raw_values: dict[str, Any] = {}
    for row in rows:
        raw = row[primary_parameter]
        key = json.dumps(raw, ensure_ascii=False, sort_keys=True)
        raw_values[key] = raw
        grouped[key].append(float(row[primary_metric]))
    group_statistics = [
        {
            primary_parameter: raw_values[key],
            "runs": len(values),
            f"mean_{primary_metric}": mean(values),
            f"std_{primary_metric}": pstdev(values) if len(values) > 1 else 0.0,
            f"min_{primary_metric}": min(values),
            f"max_{primary_metric}": max(values),
        }
        for key, values in grouped.items()
    ]
    group_statistics.sort(key=lambda item: str(item[primary_parameter]))

    x_positions = list(range(len(group_statistics)))
    labels = [str(item[primary_parameter]) for item in group_statistics]
    means = [item[f"mean_{primary_metric}"] for item in group_statistics]
    stds = [item[f"std_{primary_metric}"] for item in group_statistics]
    figure, axis = plt.subplots(figsize=(7.2, 4.4))
    for index, item in enumerate(group_statistics):
        key = json.dumps(item[primary_parameter], ensure_ascii=False, sort_keys=True)
        values = grouped[key]
        offsets = [
            index + (position - (len(values) - 1) / 2) * 0.06
            for position in range(len(values))
        ]
        axis.scatter(
            offsets,
            values,
            color="#2F6BFF",
            alpha=0.75,
            label="run" if index == 0 else None,
        )
    axis.errorbar(
        x_positions,
        means,
        yerr=stds,
        color="#D94A4A",
        marker="o",
        linewidth=1.8,
        capsize=4,
        label="mean ± SD",
    )
    axis.set_xticks(x_positions, labels)
    axis.set_xlabel(primary_parameter)
    axis.set_ylabel(primary_metric)
    axis.grid(axis="y", color="#D9D9D9", linewidth=0.7, alpha=0.7)
    axis.spines[["top", "right"]].set_visible(False)
    axis.legend(frameon=False)
    figure.tight_layout()
    figure.savefig(RESULTS_PLOT_PATH, dpi=180)
    plt.close(figure)

    result = {
        "generated_at": now_iso(),
        "engine": tasks.get("engine"),
        "engine_version": tasks.get("engine_version"),
        "model_id": tasks.get("model_id"),
        "model_revision": tasks.get("model_revision"),
        "model_code_hash": tasks.get("model_code_hash"),
        "run_count": len(rows),
        "primary_parameter": primary_parameter,
        "primary_metric": primary_metric,
        "group_statistics": group_statistics,
        "runs": rows,
        "outputs": {
            "structured_results": str(RESULTS_SUMMARY_PATH.relative_to(PROJECT_ROOT)).replace(
                "\\", "/"
            ),
            "summary_csv": str(RESULTS_CSV_PATH.relative_to(PROJECT_ROOT)).replace("\\", "/"),
            "plot": str(RESULTS_PLOT_PATH.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        },
    }
    write_json(RESULTS_SUMMARY_PATH, result)
    return {"ok": True, **result}


from __future__ import annotations

import hashlib
import json
from typing import Any

from .preparation import validate_odde_document
from .storage import (
    ACTIVE_MODEL_PATH,
    AGENT_DIR,
    MODEL_PILOT_REPORT_PATH,
    ODDE_PATH,
    SCIENTIFIC_REVIEWS_PATH,
    get_project_state,
    now_iso,
    read_json,
    update_artifacts,
    write_json,
)


REVIEW_CHECKPOINTS = (
    "odde",
    "metric_formulas",
    "behavior_rules",
    "pilot_results",
)

REVIEW_LABELS = {
    "odde": "ODD-E scientific specification",
    "metric_formulas": "metric definitions and formulas",
    "behavior_rules": "key agent behavior and interaction rules",
    "pilot_results": "actual Mesa pilot results",
}


def _canonical_hash(value: Any) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _agent_definitions() -> list[dict[str, Any]]:
    if not AGENT_DIR.exists():
        return []
    return [read_json(path) for path in sorted(AGENT_DIR.glob("*.json"))]


def _source_snapshot(checkpoint: str) -> dict[str, Any] | None:
    if checkpoint in {"odde", "metric_formulas"}:
        if not ODDE_PATH.exists():
            return None
        odde = read_json(ODDE_PATH)
        if not validate_odde_document(odde)["valid"]:
            return None
        return {"odde": odde}
    if checkpoint == "behavior_rules":
        if not ODDE_PATH.exists():
            return None
        state = get_project_state()
        definitions = _agent_definitions()
        if not state.get("artifacts", {}).get("agent_definitions") or not definitions:
            return None
        return {"odde": read_json(ODDE_PATH), "agent_definitions": definitions}
    if checkpoint == "pilot_results":
        if not ACTIVE_MODEL_PATH.exists() or not MODEL_PILOT_REPORT_PATH.exists():
            return None
        active = read_json(ACTIVE_MODEL_PATH)
        pilot = read_json(MODEL_PILOT_REPORT_PATH)
        if not active.get("pilot_passed") or not pilot.get("passed"):
            return None
        return {
            "active_model": {
                "model_id": active.get("model_id"),
                "revision": active.get("revision"),
                "code_hash": active.get("code_hash"),
            },
            "pilot_report": pilot,
        }
    raise ValueError(f"unknown scientific review checkpoint: {checkpoint!r}")


def _load_reviews() -> dict[str, Any]:
    if not SCIENTIFIC_REVIEWS_PATH.exists():
        return {"schema_version": 1, "reviews": {}}
    record = read_json(SCIENTIFIC_REVIEWS_PATH)
    if not isinstance(record, dict) or not isinstance(record.get("reviews"), dict):
        return {"schema_version": 1, "reviews": {}}
    return record


def _fingerprint(
    checkpoint: str,
    source: dict[str, Any],
    review_content: dict[str, Any],
) -> str:
    return _canonical_hash(
        {
            "checkpoint": checkpoint,
            "source": source,
            "review_content": review_content,
        }
    )


def scientific_review_status() -> dict[str, Any]:
    saved = _load_reviews()["reviews"]
    checkpoints: dict[str, Any] = {}
    prior_current = True
    for checkpoint in REVIEW_CHECKPOINTS:
        source = _source_snapshot(checkpoint)
        review = saved.get(checkpoint)
        own_current = False
        if source is not None and isinstance(review, dict) and review.get("approved"):
            content = review.get("review_content", {})
            own_current = review.get("subject_fingerprint") == _fingerprint(
                checkpoint,
                source,
                content if isinstance(content, dict) else {},
            )
        approved_current = bool(own_current and prior_current)
        checkpoints[checkpoint] = {
            "label": REVIEW_LABELS[checkpoint],
            "available": source is not None,
            "recorded": isinstance(review, dict),
            "approved_current": approved_current,
            "stale": bool(isinstance(review, dict) and not own_current),
            "reviewed_at": review.get("reviewed_at") if isinstance(review, dict) else None,
        }
        prior_current = approved_current
    next_required = next(
        (
            checkpoint
            for checkpoint in REVIEW_CHECKPOINTS
            if not checkpoints[checkpoint]["approved_current"]
        ),
        None,
    )
    return {
        "checkpoint_order": list(REVIEW_CHECKPOINTS),
        "checkpoints": checkpoints,
        "next_required": next_required,
        "pre_generation_reviews_approved": all(
            checkpoints[name]["approved_current"]
            for name in REVIEW_CHECKPOINTS[:3]
        ),
        "pilot_review_approved": checkpoints["pilot_results"]["approved_current"],
        "all_approved": all(item["approved_current"] for item in checkpoints.values()),
    }


def require_scientific_reviews(checkpoints: tuple[str, ...]) -> dict[str, Any]:
    status = scientific_review_status()
    missing = [
        checkpoint
        for checkpoint in checkpoints
        if not status["checkpoints"][checkpoint]["approved_current"]
    ]
    return {
        "ok": not missing,
        "missing_or_stale": missing,
        "status": status,
    }


def _content_errors(checkpoint: str, content: dict[str, Any]) -> list[str]:
    if checkpoint == "metric_formulas":
        metrics = content.get("metrics")
        if not isinstance(metrics, list) or not metrics:
            return ["metric_formulas review_content.metrics must be a non-empty list"]
        if any(
            not isinstance(item, dict)
            or not isinstance(item.get("name"), str)
            or not item["name"].strip()
            or not isinstance(item.get("formula"), str)
            or not item["formula"].strip()
            for item in metrics
        ):
            return ["each reviewed metric must contain non-empty name and formula strings"]
    if checkpoint == "behavior_rules":
        rules = content.get("rules")
        if not isinstance(rules, list) or not rules:
            return ["behavior_rules review_content.rules must be a non-empty list"]
        if any(
            not isinstance(item, dict)
            or not isinstance(item.get("agent_type"), str)
            or not item["agent_type"].strip()
            or not isinstance(item.get("rule"), str)
            or not item["rule"].strip()
            for item in rules
        ):
            return ["each reviewed behavior must contain non-empty agent_type and rule strings"]
    return []


def record_scientific_review(
    checkpoint: str,
    review_content: dict[str, Any],
    user_confirmed: bool,
) -> dict[str, Any]:
    if checkpoint not in REVIEW_CHECKPOINTS:
        return {
            "ok": False,
            "reason": f"checkpoint must be one of {list(REVIEW_CHECKPOINTS)}",
        }
    if not isinstance(review_content, dict):
        return {"ok": False, "reason": "review_content must be an object"}
    source = _source_snapshot(checkpoint)
    if source is None:
        return {
            "ok": False,
            "reason": f"{checkpoint} review subject is not ready or is not valid",
            "status": scientific_review_status(),
        }
    checkpoint_index = REVIEW_CHECKPOINTS.index(checkpoint)
    prerequisites = REVIEW_CHECKPOINTS[:checkpoint_index]
    gate = require_scientific_reviews(prerequisites)
    if not gate["ok"]:
        return {
            "ok": False,
            "reason": "earlier scientific review checkpoints must be approved first",
            "missing_or_stale": gate["missing_or_stale"],
            "status": gate["status"],
        }
    errors = _content_errors(checkpoint, review_content)
    if errors:
        return {"ok": False, "errors": errors}
    if not user_confirmed:
        return {
            "ok": False,
            "requires_user_confirmation": True,
            "checkpoint": checkpoint,
            "label": REVIEW_LABELS[checkpoint],
            "review_subject": source,
            "proposed_review_content": review_content,
        }
    stored = _load_reviews()
    stored["reviews"][checkpoint] = {
        "checkpoint": checkpoint,
        "label": REVIEW_LABELS[checkpoint],
        "approved": True,
        "review_content": review_content,
        "subject_fingerprint": _fingerprint(checkpoint, source, review_content),
        "reviewed_at": now_iso(),
        "reviewer": "Harness user",
    }
    write_json(SCIENTIFIC_REVIEWS_PATH, stored)
    update_artifacts(scientific_reviews=True)
    return {
        "ok": True,
        "checkpoint": checkpoint,
        "recorded": True,
        "status": scientific_review_status(),
    }

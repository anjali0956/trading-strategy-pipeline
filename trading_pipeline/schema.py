from __future__ import annotations

from typing import Any


SPEC_SCHEMA = {
    "type": "object",
    "required": [
        "strategy_id",
        "instrument",
        "timeframe",
        "data_source",
        "entry_conditions",
        "exit_conditions",
        "position_sizing_rule",
        "stop_loss_rule",
        "take_profit_rule",
        "session_filters",
        "risk_controls",
        "explicit_ambiguities",
    ],
}


def validate_spec(spec: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for key in SPEC_SCHEMA["required"]:
        if key not in spec:
            errors.append(f"missing required field: {key}")
    if errors:
        return errors

    if not isinstance(spec["entry_conditions"], list) or not spec["entry_conditions"]:
        errors.append("entry_conditions must be a non-empty list")
    else:
        for idx, item in enumerate(spec["entry_conditions"]):
            if not isinstance(item, dict):
                errors.append(f"entry_conditions[{idx}] must be an object")
                continue
            for field in ("condition_id", "expression", "indicators_required"):
                if field not in item:
                    errors.append(f"entry_conditions[{idx}] missing {field}")

    if not isinstance(spec["exit_conditions"], list) or not spec["exit_conditions"]:
        errors.append("exit_conditions must be a non-empty list")
    if not isinstance(spec["session_filters"], list):
        errors.append("session_filters must be a list")
    if not isinstance(spec["risk_controls"], list):
        errors.append("risk_controls must be a list")

    ambiguities = spec.get("explicit_ambiguities")
    if not isinstance(ambiguities, list) or len(ambiguities) < 3:
        errors.append("explicit_ambiguities must contain at least 3 items")
    else:
        for idx, item in enumerate(ambiguities):
            if not isinstance(item, dict):
                errors.append(f"explicit_ambiguities[{idx}] must be an object")
                continue
            for field in ("ambiguity", "assumption_used_for_backtest", "impact_if_different"):
                value = item.get(field)
                if not isinstance(value, str) or len(value.strip()) < 10:
                    errors.append(f"explicit_ambiguities[{idx}].{field} must be substantive text")

    return errors

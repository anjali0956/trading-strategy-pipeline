from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent


def _load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> int:
    required_paths = [
        ROOT / "strategies.json",
        ROOT / "data_manifest.json",
        ROOT / "metrics.json",
        ROOT / "critiques.json",
        ROOT / "report.md",
        ROOT / "walk_forward.json",
        ROOT / "parameter_sensitivity.json",
        ROOT / "adversarial_scenarios.json",
        ROOT / "comparative_brief.md",
        ROOT / "llm_calls.jsonl",
        ROOT / "backtest_assumptions.json",
        ROOT / "validation.json",
    ]
    for path in required_paths:
        _assert(path.exists(), f"missing required artifact: {path.name}")

    strategies = _load_json(ROOT / "strategies.json")
    _load_json(ROOT / "data_manifest.json")
    metrics = _load_json(ROOT / "metrics.json")
    critiques = _load_json(ROOT / "critiques.json")
    _load_json(ROOT / "walk_forward.json")
    _load_json(ROOT / "parameter_sensitivity.json")
    _load_json(ROOT / "adversarial_scenarios.json")
    assumptions = _load_json(ROOT / "backtest_assumptions.json")

    required_spec_fields = [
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
    ]

    for strategy in strategies:
        sid = str(strategy["id"])
        spec_path = ROOT / "specs" / f"{sid}.json"
        ledger_path = ROOT / "ledgers" / f"{sid}.csv"
        _assert(spec_path.exists(), f"missing spec for {sid}")
        _assert(ledger_path.exists(), f"missing ledger for {sid}")
        spec = _load_json(spec_path)
        for field in required_spec_fields:
            _assert(field in spec, f"{sid} spec missing field {field}")
        ambiguities = spec["explicit_ambiguities"]
        _assert(isinstance(ambiguities, list) and len(ambiguities) >= 3, f"{sid} needs at least 3 ambiguities")
        for item in ambiguities:
            for field in ("ambiguity", "assumption_used_for_backtest", "impact_if_different"):
                _assert(isinstance(item.get(field), str) and len(item[field].strip()) >= 10, f"{sid} ambiguity field {field} must be substantive")

        with ledger_path.open("r", encoding="utf-8") as handle:
            ledger_rows = list(csv.DictReader(handle))
        _assert(sid in metrics, f"missing metrics for {sid}")
        strategy_metrics = metrics[sid]
        _assert("reconciliation" in strategy_metrics, f"missing reconciliation block for {sid}")
        _assert(strategy_metrics["reconciliation"]["passed"] is True, f"reconciliation failed for {sid}")
        _assert(int(strategy_metrics["number_of_trades"]) == len(ledger_rows), f"trade count mismatch for {sid}")
        ledger_total_pnl = round(sum(float(row["pnl"]) for row in ledger_rows), 6)
        _assert(abs(ledger_total_pnl - float(strategy_metrics["total_pnl"])) <= 1e-6, f"ledger pnl mismatch for {sid}")
        _assert(sid in critiques, f"missing critique for {sid}")
        _assert(sid in assumptions and assumptions[sid], f"missing backtest assumptions for {sid}")

    with (ROOT / "llm_calls.jsonl").open("r", encoding="utf-8") as handle:
        llm_records = [json.loads(line) for line in handle if line.strip()]
    _assert(llm_records, "llm_calls.jsonl is empty")
    observed_stages = {record["stage"] for record in llm_records}
    required_llm_stages = {
        "formalization",
        "critique",
        "parameter_sensitivity_interpretation",
        "adversarial_scenario_generation",
    }
    _assert(required_llm_stages.issubset(observed_stages), "llm call logs missing one or more required stages")
    _assert(all(not str(record.get("output_artifact", "")).endswith("metrics.json") for record in llm_records), "metrics must not be produced by an LLM stage")

    if any(str(item["id"]) == "C" for item in strategies):
        c_critique = json.dumps(critiques["C"]).lower()
        report_text = (ROOT / "report.md").read_text(encoding="utf-8").lower()
        brief_text = (ROOT / "comparative_brief.md").read_text(encoding="utf-8").lower()
        _assert("high risk" in c_critique, "Strategy C must be flagged as high risk in critiques")
        _assert(("high risk" in report_text) or ("high-risk" in report_text), "Strategy C must be flagged as high risk in report")
        _assert(("high risk" in brief_text) or ("high-risk" in brief_text), "Strategy C must be flagged as high risk in comparative brief")

    print("Validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

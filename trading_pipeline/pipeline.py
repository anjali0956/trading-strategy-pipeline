from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .adversarial import run_adversarial_scenarios
from .backtest import backtest_rows, backtest_strategy
from .brief import build_comparative_brief
from .critique import critique_strategies
from .data import fetch_or_simulate_data, load_ohlcv
from .formalize import formalize_strategies
from .io_utils import ensure_dir, read_json, write_json, write_text
from .llm import LLMClient
from .metrics import compute_metrics
from .report import build_report
from .schema import validate_spec
from .sensitivity import run_parameter_sensitivity
from .stages import ORDERED_STAGES, Stage


class StageTracker:
    def __init__(self, output_dir: Path) -> None:
        self.output_dir = output_dir
        self.current_index = 0
        self.history: list[dict[str, Any]] = []
        self.advance(Stage.INIT, details={"message": "pipeline initialized"})

    def advance(self, stage: Stage, details: dict[str, Any] | None = None) -> None:
        expected = ORDERED_STAGES[self.current_index]
        if stage.value != expected:
            raise RuntimeError(f"stage order violation: expected {expected}, got {stage.value}")
        self.history.append(
            {
                "stage": stage.value,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "details": details or {},
            }
        )
        write_json(self.output_dir / "stage_history.json", self.history)
        self.current_index += 1


def _write_ledger_csv(path: Path, ledger: list[dict[str, Any]]) -> None:
    ensure_dir(path.parent)
    required_columns = [
        "strategy_id",
        "entry_time",
        "exit_time",
        "direction",
        "entry_price",
        "exit_price",
        "size",
        "pnl",
        "return_pct",
        "exit_reason",
    ]
    extra_columns = sorted({key for row in ledger for key in row.keys()} - set(required_columns))
    columns = required_columns + extra_columns
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in ledger:
            writer.writerow(row)


def _run_robustness_tests(ledgers: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    for sid, ledger in ledgers.items():
        stressed = []
        for trade in ledger:
            pnl = float(trade["pnl"])
            if pnl > 0:
                stressed.append(pnl * 0.9)
            elif pnl < 0:
                stressed.append(pnl * 1.1)
            else:
                stressed.append(0.0)
        baseline = sum(float(item["pnl"]) for item in ledger)
        stress = sum(stressed)
        results[sid] = {
            "test_name": "deterministic_10_percent_pnl_stress",
            "baseline_total_pnl": round(baseline, 6),
            "stressed_total_pnl": round(stress, 6),
            "stress_pnl_delta": round(stress - baseline, 6),
        }
    return results


def _split_walk_forward_windows(data_rows: list[dict[str, Any]], window_count: int = 3) -> list[dict[str, Any]]:
    if not data_rows:
        return []
    total = len(data_rows)
    base = total // window_count
    remainder = total % window_count
    windows: list[dict[str, Any]] = []
    start_idx = 0
    for idx in range(window_count):
        extra = 1 if idx < remainder else 0
        end_idx = start_idx + base + extra
        rows = data_rows[start_idx:end_idx]
        windows.append(
            {
                "window_index": idx + 1,
                "start_index": start_idx,
                "end_index": max(end_idx - 1, start_idx),
                "start_time": rows[0]["timestamp"] if rows else None,
                "end_time": rows[-1]["timestamp"] if rows else None,
                "rows": rows,
            }
        )
        start_idx = end_idx
    return windows


def _classify_walk_forward(window_metrics: list[dict[str, Any]]) -> str:
    if len(window_metrics) < 3 or any(item["number_of_trades"] == 0 for item in window_metrics):
        return "insufficient_data"
    returns = [float(item["total_return"]) for item in window_metrics]
    if returns[0] > returns[1] > returns[2]:
        return "degrading"
    span = max(returns) - min(returns)
    mean_abs = sum(abs(value) for value in returns) / len(returns)
    if span <= max(0.02, mean_abs * 0.5):
        return "stable"
    return "unstable"


def _run_walk_forward(
    specs: dict[str, dict[str, Any]],
    data_by_strategy: dict[str, Any],
) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for sid, spec in specs.items():
        data_rows = load_ohlcv(data_by_strategy[sid].csv_path)
        windows = _split_walk_forward_windows(data_rows, 3)
        starting_equity = 1000.0 if "double after each loss" in spec["position_sizing_rule"].lower() else 10000.0
        per_window: list[dict[str, Any]] = []
        for window in windows:
            window_rows = window["rows"]
            if len(window_rows) < 2:
                metrics = compute_metrics([], window_rows, starting_equity=starting_equity)
                trade_count = 0
            else:
                result = backtest_rows(spec, window_rows)
                metrics = compute_metrics(result.ledger, window_rows, starting_equity=starting_equity)
                trade_count = len(result.ledger)
            per_window.append(
                {
                    "window_index": window["window_index"],
                    "start_time": window["start_time"],
                    "end_time": window["end_time"],
                    "rows": len(window_rows),
                    "trade_count": trade_count,
                    "metrics": metrics,
                }
            )
        results[sid] = {
            "strategy_id": sid,
            "classification": _classify_walk_forward([item["metrics"] for item in per_window]),
            "windows": per_window,
        }
    return results


def _validate_artifacts(output_dir: Path, strategies: list[dict[str, Any]]) -> dict[str, Any]:
    missing: list[str] = []
    for strategy in strategies:
        sid = str(strategy["id"])
        required_paths = [
            output_dir / "specs" / f"{sid}.json",
            output_dir / "ledgers" / f"{sid}.csv",
            output_dir / "metrics.json",
            output_dir / "walk_forward.json",
            output_dir / "parameter_sensitivity.json",
            output_dir / "adversarial_scenarios.json",
            output_dir / "comparative_brief.md",
            output_dir / "llm_calls.jsonl",
        ]
        for path in required_paths:
            if not path.exists():
                missing.append(str(path))
    critique_bundle = output_dir / "critiques.json"
    if not critique_bundle.exists():
        missing.append(str(critique_bundle))
    stage_history = read_json(output_dir / "stage_history.json")
    ordered_names = [item["stage"] for item in stage_history]
    return {
        "artifact_check_passed": not missing,
        "missing_artifacts": missing,
        "stage_history_matches_required_order": ordered_names == ORDERED_STAGES[:-2],
    }


def run_pipeline(strategies_path: Path, output_dir: Path) -> dict[str, Any]:
    ensure_dir(output_dir)
    write_text(output_dir / "llm_calls.jsonl", "")
    tracker = StageTracker(output_dir)
    strategies = read_json(strategies_path)
    tracker.advance(Stage.STRATEGIES_LOADED, details={"count": len(strategies), "source": str(strategies_path)})

    data_by_strategy, data_manifest = fetch_or_simulate_data(strategies, output_dir)
    tracker.advance(Stage.DATA_FETCHED_OR_SIMULATED, details={"datasets": len(data_manifest["datasets"])})

    llm_client = LLMClient()
    data_sources = {sid: item.source for sid, item in data_by_strategy.items()}
    specs = formalize_strategies(strategies, data_sources, output_dir, llm_client)
    tracker.advance(Stage.STRATEGIES_FORMALISED, details={"provider": llm_client.provider, "count": len(specs)})

    validation_errors: dict[str, list[str]] = {}
    for sid, spec in specs.items():
        errors = validate_spec(spec)
        if errors:
            validation_errors[sid] = errors
    write_json(output_dir / "spec_validation.json", validation_errors)
    if validation_errors:
        raise RuntimeError(f"spec validation failed: {json.dumps(validation_errors, indent=2)}")
    tracker.advance(Stage.SPECS_VALIDATED, details={"count": len(specs)})

    backtests: dict[str, dict[str, Any]] = {}
    ledgers: dict[str, list[dict[str, Any]]] = {}
    backtest_assumptions: dict[str, list[str]] = {}
    for strategy in strategies:
        sid = str(strategy["id"])
        result = backtest_strategy(specs[sid], str(data_by_strategy[sid].csv_path))
        backtests[sid] = result.summary
        ledgers[sid] = result.ledger
        backtest_assumptions[sid] = result.assumptions
    write_json(output_dir / "backtest_assumptions.json", backtest_assumptions)
    write_json(output_dir / "backtests.json", backtests)
    tracker.advance(Stage.BACKTESTS_EXECUTED, details={"count": len(backtests)})

    for sid, ledger in ledgers.items():
        _write_ledger_csv(output_dir / "ledgers" / f"{sid}.csv", ledger)
    tracker.advance(Stage.LEDGERS_WRITTEN, details={"count": len(ledgers)})

    metrics_by_strategy: dict[str, dict[str, Any]] = {}
    for sid, ledger in ledgers.items():
        spec = specs[sid]
        starting_equity = 1000.0 if "double after each loss" in spec["position_sizing_rule"].lower() else 10000.0
        data_rows = load_ohlcv(data_by_strategy[sid].csv_path)
        metrics = compute_metrics(ledger, data_rows, starting_equity=starting_equity)
        metrics_by_strategy[sid] = metrics
    write_json(output_dir / "metrics.json", metrics_by_strategy)
    tracker.advance(Stage.METRICS_COMPUTED, details={"count": len(metrics_by_strategy)})

    critiques = critique_strategies(strategies, specs, metrics_by_strategy, ledgers, backtest_assumptions, output_dir, llm_client)
    tracker.advance(Stage.STRATEGIES_CRITIQUED, details={"count": len(critiques)})

    robustness = _run_robustness_tests(ledgers)
    walk_forward = _run_walk_forward(specs, data_by_strategy)
    parameter_sensitivity = run_parameter_sensitivity(strategies, specs, data_by_strategy, output_dir, llm_client)
    adversarial_scenarios = run_adversarial_scenarios(specs, backtest_assumptions, output_dir, llm_client)
    write_json(output_dir / "robustness.json", robustness)
    write_json(output_dir / "walk_forward.json", walk_forward)
    write_json(output_dir / "parameter_sensitivity.json", parameter_sensitivity)
    write_json(output_dir / "adversarial_scenarios.json", adversarial_scenarios)
    tracker.advance(
        Stage.OPTIONAL_ROBUSTNESS_TESTS_COMPLETE,
        details={
            "robustness_count": len(robustness),
            "walk_forward_count": len(walk_forward),
            "parameter_sensitivity_count": len(parameter_sensitivity),
            "adversarial_count": len(adversarial_scenarios),
        },
    )

    report = build_report(strategies, specs, metrics_by_strategy, critiques, robustness)
    write_text(output_dir / "report.md", report)
    comparative_brief = build_comparative_brief(
        strategies,
        specs,
        metrics_by_strategy,
        walk_forward,
        parameter_sensitivity,
        critiques,
    )
    write_text(output_dir / "comparative_brief.md", comparative_brief)
    tracker.advance(Stage.REPORT_GENERATED, details={"path": str(output_dir / 'report.md')})

    validation = _validate_artifacts(output_dir, strategies)
    write_json(output_dir / "validation.json", validation)
    tracker.advance(Stage.VALIDATION_COMPLETE, details=validation)

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "strategies": [str(strategy["id"]) for strategy in strategies],
        "output_dir": str(output_dir),
        "llm_provider": llm_client.provider,
        "report_path": str(output_dir / "report.md"),
        "validation": validation,
    }
    write_json(output_dir / "results_summary.json", summary)
    tracker.advance(Stage.RESULTS_FINALISED, details={"summary_path": str(output_dir / 'results_summary.json')})
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Replayable trading strategy analysis pipeline")
    parser.add_argument("--strategies", default="strategies.json", help="Path to strategies.json")
    parser.add_argument("--output", default=".", help="Output directory")
    args = parser.parse_args()
    run_pipeline(Path(args.strategies), Path(args.output))
    return 0

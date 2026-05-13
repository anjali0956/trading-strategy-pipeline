from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from .backtest import backtest_rows
from .data import load_ohlcv
from .io_utils import write_text
from .llm import LLMClient
from .llm_logging import append_llm_call_log
from .metrics import compute_metrics


def _heatmap_table(rows: list[dict[str, Any]], parameter_label: str) -> str:
    header = f"| {parameter_label} | trades | total_return | max_drawdown | profit_factor |"
    sep = "|---|---:|---:|---:|---:|"
    body = [
        f"| {row['parameter_value']} | {row['metrics']['number_of_trades']} | {row['metrics']['total_return']} | {row['metrics']['max_drawdown']} | {row['metrics']['profit_factor']} |"
        for row in rows
    ]
    return "\n".join([header, sep, *body])


def _mock_interpretation(strategy_id: str, parameter_name: str, rows: list[dict[str, Any]]) -> str:
    tradeful = [row for row in rows if row["metrics"]["number_of_trades"] > 0]
    if not tradeful:
        return f"Strategy {strategy_id} sensitivity interpretation: all swept values produced zero trades, so the strategy appears uninformative over this dataset and is highly sensitive to regime or signal availability."
    if len(tradeful) <= max(1, len(rows) // 3):
        best = max(tradeful, key=lambda row: row["metrics"]["total_return"])
        return (
            f"Strategy {strategy_id} sensitivity interpretation: only {len(tradeful)} of {len(rows)} swept values generated trades, which suggests sharp tuning risk and a fragile parameter surface. "
            f"The lone active region centers on {best['parameter_value']}, so the result looks highly dependent on threshold placement rather than broadly robust."
        )
    best = max(tradeful, key=lambda row: row["metrics"]["total_return"])
    worst = min(tradeful, key=lambda row: row["metrics"]["total_return"])
    span = max(row["metrics"]["total_return"] for row in tradeful) - min(row["metrics"]["total_return"] for row in tradeful)
    stability = "fragile" if span > 0.05 else "moderately stable"
    return (
        f"Strategy {strategy_id} sensitivity interpretation: varying {parameter_name} changes outcomes from "
        f"{worst['metrics']['total_return']} to {best['metrics']['total_return']}, which suggests the parameter surface is {stability}. "
        f"The best deterministic result occurs at {best['parameter_value']}, but that should not be treated as an optimized live setting without out-of-sample confirmation."
    )


def _interpretation_prompt(
    strategy_id: str,
    strategy_name: str,
    parameter_name: str,
    base_value: float,
    assumption_note: str,
    rows: list[dict[str, Any]],
    heatmap_table: str,
) -> str:
    compact_rows = [
        {
            "parameter_value": row["parameter_value"],
            "number_of_trades": row["metrics"]["number_of_trades"],
            "total_return": row["metrics"]["total_return"],
            "profit_factor": row["metrics"]["profit_factor"],
            "max_drawdown": row["metrics"]["max_drawdown"],
        }
        for row in rows
    ]
    return (
        "Interpret the deterministic parameter sensitivity results below.\n"
        "Do not recompute performance metrics.\n"
        "Comment on whether the strategy looks robust or fragile to the parameter changes, whether there is evidence of sharp tuning risk, and whether the results suggest a flat or unstable response surface.\n"
        "Keep the interpretation concise and analytical.\n\n"
        f"Strategy: {strategy_id} - {strategy_name}\n"
        f"Parameter swept: {parameter_name}\n"
        f"Base value: {base_value}\n"
        f"Assumption note: {assumption_note}\n\n"
        f"Sweep results summary:\n{json.dumps(compact_rows, indent=2)}\n\n"
        f"Heatmap-style table:\n{heatmap_table}\n"
    )


def run_parameter_sensitivity(
    strategies: list[dict[str, Any]],
    specs: dict[str, dict[str, Any]],
    data_by_strategy: dict[str, Any],
    output_dir: Path,
    llm_client: LLMClient,
) -> dict[str, Any]:
    results: dict[str, Any] = {}
    llm_dir = output_dir / "llm" / "sensitivity"
    strategy_lookup = {str(item["id"]): item for item in strategies}

    sweep_configs = {
        "A": {
            "parameter_name": "breakout_threshold_pips",
            "base_value": 5.0,
            "values": [2.5, 3.75, 5.0, 6.25, 7.5],
            "assumption_note": "Breakout threshold is swept by +/-50% around 5 pips while all other rules remain fixed.",
        },
        "B": {
            "parameter_name": "rsi_entry_threshold",
            "base_value": 25.0,
            "values": [12.5, 18.75, 25.0, 31.25, 37.5],
            "assumption_note": "RSI entry threshold is swept by +/-50% around 25. The add-on threshold is shifted in lockstep using entry threshold minus 5 RSI points.",
        },
    }

    for sid, config in sweep_configs.items():
        if sid not in specs:
            continue
        spec = specs[sid]
        strategy = strategy_lookup[sid]
        data_rows = load_ohlcv(data_by_strategy[sid].csv_path)
        starting_equity = 1000.0 if "double after each loss" in spec["position_sizing_rule"].lower() else 10000.0
        sweep_rows: list[dict[str, Any]] = []

        for value in config["values"]:
            run_spec = copy.deepcopy(spec)
            run_spec["parameter_overrides"] = {config["parameter_name"]: value}
            if sid == "B":
                run_spec["parameter_overrides"]["rsi_add_threshold"] = max(value - 5.0, 1.0)
            result = backtest_rows(run_spec, data_rows)
            metrics = compute_metrics(result.ledger, data_rows, starting_equity=starting_equity)
            sweep_rows.append(
                {
                    "parameter_value": value,
                    "metrics": metrics,
                }
            )

        heatmap = _heatmap_table(sweep_rows, config["parameter_name"])
        prompt = _interpretation_prompt(
            sid,
            strategy["name"],
            config["parameter_name"],
            config["base_value"],
            config["assumption_note"],
            sweep_rows,
            heatmap,
        )
        response = llm_client.complete_text(prompt)
        write_text(llm_dir / f"{sid}_prompt.txt", prompt)
        interpretation = response.content if response.provider != "mock" else _mock_interpretation(sid, config["parameter_name"], sweep_rows)
        write_text(llm_dir / f"{sid}_response.txt", interpretation)
        append_llm_call_log(
            output_dir=output_dir,
            stage="parameter_sensitivity_interpretation",
            strategy_id=sid,
            provider=response.provider,
            model=response.model,
            prompt=prompt,
            input_artifacts=[
                str(data_by_strategy[sid].csv_path),
                str(output_dir / "metrics.json"),
            ],
            output_artifact=str(output_dir / "parameter_sensitivity.json"),
        )

        results[sid] = {
            "strategy_id": sid,
            "parameter_name": config["parameter_name"],
            "base_value": config["base_value"],
            "sweep_values": config["values"],
            "assumption_note": config["assumption_note"],
            "table": sweep_rows,
            "heatmap_style_table": heatmap,
            "interpretation": {
                "provider": response.provider,
                "model": response.model,
                "text": interpretation,
            },
        }
    return results

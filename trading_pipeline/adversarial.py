from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .backtest import backtest_rows
from .io_utils import write_text
from .llm import LLMClient
from .llm_logging import append_llm_call_log
from .metrics import compute_metrics


def _mock_scenarios(spec: dict[str, Any]) -> list[dict[str, Any]]:
    sid = str(spec["strategy_id"])
    if spec["instrument"] == "EURUSD=X":
        return [
            {
                "scenario_id": f"{sid}_1",
                "scenario_description": "Slow London drift followed by repeated false breakout whipsaws around the opening range.",
                "generated_path_assumptions": {
                    "pattern_type": "whipsaw_range",
                    "bars": 192,
                    "timeframe_minutes": 15,
                    "initial_price": 1.08,
                    "seed": 501,
                    "segments": [
                        {"length": 32, "drift_per_bar": 0.00002, "noise_scale": 0.00008},
                        {"length": 96, "drift_per_bar": 0.0, "noise_scale": 0.0009},
                        {"length": 64, "drift_per_bar": -0.00003, "noise_scale": 0.0002},
                    ],
                },
            },
            {
                "scenario_id": f"{sid}_2",
                "scenario_description": "Compressed early range followed by one-sided trend acceleration that punishes the opposite breakout.",
                "generated_path_assumptions": {
                    "pattern_type": "trend_break",
                    "bars": 192,
                    "timeframe_minutes": 15,
                    "initial_price": 1.08,
                    "seed": 502,
                    "segments": [
                        {"length": 24, "drift_per_bar": 0.0, "noise_scale": 0.00005},
                        {"length": 48, "drift_per_bar": -0.00035, "noise_scale": 0.00012},
                        {"length": 120, "drift_per_bar": -0.00012, "noise_scale": 0.00018},
                    ],
                },
            },
            {
                "scenario_id": f"{sid}_3",
                "scenario_description": "Low-volatility stagnation that rarely follows through enough to reach target before end-of-day.",
                "generated_path_assumptions": {
                    "pattern_type": "dead_session",
                    "bars": 192,
                    "timeframe_minutes": 15,
                    "initial_price": 1.08,
                    "seed": 503,
                    "segments": [
                        {"length": 192, "drift_per_bar": 0.0, "noise_scale": 0.00004},
                    ],
                },
            },
        ]
    if spec["instrument"] == "QQQ":
        return [
            {
                "scenario_id": f"{sid}_1",
                "scenario_description": "Persistent downtrend where oversold conditions deepen instead of mean reverting.",
                "generated_path_assumptions": {
                    "pattern_type": "persistent_selloff",
                    "bars": 192,
                    "timeframe_minutes": 15,
                    "initial_price": 400.0,
                    "seed": 601,
                    "segments": [
                        {"length": 144, "drift_per_bar": -1.4, "noise_scale": 0.4},
                        {"length": 48, "drift_per_bar": -0.3, "noise_scale": 0.5},
                    ],
                },
            },
            {
                "scenario_id": f"{sid}_2",
                "scenario_description": "High-volatility chop that repeatedly crosses RSI thresholds but fails to sustain exits cleanly.",
                "generated_path_assumptions": {
                    "pattern_type": "volatile_chop",
                    "bars": 192,
                    "timeframe_minutes": 15,
                    "initial_price": 400.0,
                    "seed": 602,
                    "segments": [
                        {"length": 192, "drift_per_bar": 0.0, "noise_scale": 2.1},
                    ],
                },
            },
            {
                "scenario_id": f"{sid}_3",
                "scenario_description": "Strong uptrend with shallow pullbacks that leaves the entry threshold idle for most of the sample.",
                "generated_path_assumptions": {
                    "pattern_type": "missed_reversion",
                    "bars": 192,
                    "timeframe_minutes": 15,
                    "initial_price": 400.0,
                    "seed": 603,
                    "segments": [
                        {"length": 192, "drift_per_bar": 0.9, "noise_scale": 0.3},
                    ],
                },
            },
        ]
    return [
        {
            "scenario_id": f"{sid}_1",
            "scenario_description": "Long clustered losing streak designed to trigger martingale drawdown acceleration quickly.",
            "generated_path_assumptions": {
                "pattern_type": "loss_streak",
                "bars": 120,
                "timeframe_minutes": 1,
                "initial_price": 100.0,
                "seed": 701,
                "segments": [
                    {"length": 40, "drift_per_bar": -0.4, "noise_scale": 0.05},
                    {"length": 80, "drift_per_bar": 0.05, "noise_scale": 0.08},
                ],
            },
        },
        {
            "scenario_id": f"{sid}_2",
            "scenario_description": "Alternating choppy path that creates frequent resets but poor net expectancy after escalation cycles.",
            "generated_path_assumptions": {
                "pattern_type": "alternating_whipsaw",
                "bars": 120,
                "timeframe_minutes": 1,
                "initial_price": 100.0,
                "seed": 702,
                "segments": [
                    {"length": 120, "drift_per_bar": 0.0, "noise_scale": 0.35},
                ],
            },
        },
        {
            "scenario_id": f"{sid}_3",
            "scenario_description": "Gap-like downward shocks that concentrate losses into short clusters and test stop rules.",
            "generated_path_assumptions": {
                "pattern_type": "shock_clusters",
                "bars": 120,
                "timeframe_minutes": 1,
                "initial_price": 100.0,
                "seed": 703,
                "segments": [
                    {"length": 30, "drift_per_bar": 0.02, "noise_scale": 0.08},
                    {"length": 30, "drift_per_bar": -1.2, "noise_scale": 0.12},
                    {"length": 60, "drift_per_bar": 0.01, "noise_scale": 0.15},
                ],
            },
        },
    ]


def _scenario_prompt(spec: dict[str, Any], assumptions: list[str]) -> str:
    schema = {
        "type": "array",
        "length": 3,
        "item_required_fields": ["scenario_id", "scenario_description", "generated_path_assumptions"],
        "generated_path_assumptions_required_fields": [
            "pattern_type",
            "bars",
            "timeframe_minutes",
            "initial_price",
            "seed",
            "segments",
        ],
    }
    return (
        "Propose exactly 3 synthetic price path scenarios designed to stress or break the trading strategy below.\n"
        "Return JSON only.\n"
        "Do not compute performance.\n"
        "Each scenario must include a description and deterministic path-generation assumptions.\n"
        "Keep the path assumptions compatible with a deterministic segmented random-walk generator using the required schema.\n\n"
        f"Strategy spec:\n{json.dumps(spec, indent=2)}\n\n"
        f"Documented assumptions:\n{json.dumps(assumptions, indent=2)}\n\n"
        f"Required output schema:\n{json.dumps(schema, indent=2)}\n"
    )


def _generate_rows_from_scenario(path_assumptions: dict[str, Any]) -> list[dict[str, Any]]:
    seed = int(path_assumptions["seed"])
    initial_price = float(path_assumptions["initial_price"])
    timeframe_minutes = int(path_assumptions["timeframe_minutes"])
    segments = path_assumptions["segments"]
    rng = random.Random(seed)
    rows: list[dict[str, Any]] = []
    current_price = initial_price
    current_time = datetime(2024, 2, 1, tzinfo=timezone.utc)
    for segment in segments:
        length = int(segment["length"])
        drift = float(segment["drift_per_bar"])
        noise_scale = float(segment["noise_scale"])
        for _ in range(length):
            open_price = current_price
            delta = drift + rng.gauss(0.0, noise_scale)
            close_price = max(open_price + delta, 0.0001)
            wiggle = abs(delta) + max(noise_scale, 0.0001)
            high_price = max(open_price, close_price) + wiggle * 0.35
            low_price = max(min(open_price, close_price) - wiggle * 0.35, 0.0001)
            rows.append(
                {
                    "timestamp": current_time.isoformat(),
                    "open": round(open_price, 6),
                    "high": round(high_price, 6),
                    "low": round(low_price, 6),
                    "close": round(close_price, 6),
                    "volume": 0.0,
                }
            )
            current_price = close_price
            current_time += timedelta(minutes=timeframe_minutes)
    return rows


def _failure_mode(spec: dict[str, Any], metrics: dict[str, Any]) -> str:
    if metrics["number_of_trades"] == 0:
        return "No-trade failure: the strategy never engaged under the adversarial path."
    if "double after each loss" in spec["position_sizing_rule"].lower():
        if metrics["max_drawdown"] >= 200:
            return "Martingale failure: drawdown acceleration pushed the strategy into capital impairment near or beyond the stop rule."
        if metrics["largest_losing_streak"] >= 5:
            return "Martingale stress: clustered losses caused path-dependent exposure escalation."
    if metrics["max_drawdown"] > abs(metrics["total_pnl"]) and metrics["total_pnl"] <= 0:
        return "Drawdown-dominant failure: adverse path persistence overwhelmed the strategy before recovery."
    if metrics["number_of_trades"] > 0 and metrics["win_rate"] < 0.35:
        return "Signal-quality failure: entries became poorly timed under the adversarial regime."
    return "Fragility observed: results deteriorated materially under the synthetic stress path."


def run_adversarial_scenarios(
    specs: dict[str, dict[str, Any]],
    backtest_assumptions: dict[str, list[str]],
    output_dir: Path,
    llm_client: LLMClient,
) -> dict[str, Any]:
    results: dict[str, Any] = {}
    llm_dir = output_dir / "llm" / "adversarial"
    for sid, spec in specs.items():
        assumptions = backtest_assumptions.get(sid, [])
        prompt = _scenario_prompt(spec, assumptions)
        response = llm_client.complete_json(prompt)
        write_text(llm_dir / f"{sid}_prompt.txt", prompt)
        if response.provider == "mock":
            scenarios = _mock_scenarios(spec)
            raw_response = json.dumps(scenarios, indent=2)
        else:
            raw_response = response.content
            scenarios = json.loads(raw_response)
        write_text(llm_dir / f"{sid}_response.txt", raw_response)
        append_llm_call_log(
            output_dir=output_dir,
            stage="adversarial_scenario_generation",
            strategy_id=sid,
            provider=response.provider,
            model=response.model,
            prompt=prompt,
            input_artifacts=[
                str(output_dir / "specs" / f"{sid}.json"),
                str(output_dir / "backtest_assumptions.json"),
            ],
            output_artifact=str(output_dir / "adversarial_scenarios.json"),
        )

        starting_equity = 1000.0 if "double after each loss" in spec["position_sizing_rule"].lower() else 10000.0
        scenario_results: list[dict[str, Any]] = []
        for scenario in scenarios:
            path_assumptions = scenario["generated_path_assumptions"]
            rows = _generate_rows_from_scenario(path_assumptions)
            backtest = backtest_rows(spec, rows)
            metrics = compute_metrics(backtest.ledger, rows, starting_equity=starting_equity)
            scenario_results.append(
                {
                    "scenario_id": scenario["scenario_id"],
                    "scenario_description": scenario["scenario_description"],
                    "generated_path_assumptions": path_assumptions,
                    "backtest_result": {
                        "summary": backtest.summary,
                        "metrics": metrics,
                    },
                    "failure_mode_observed": _failure_mode(spec, metrics),
                }
            )

        results[sid] = {
            "strategy_id": sid,
            "provider": response.provider,
            "model": response.model,
            "scenarios": scenario_results,
        }
    return results

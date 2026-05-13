from __future__ import annotations

import json
import statistics
from datetime import datetime
from pathlib import Path
from typing import Any

from .io_utils import write_json, write_text
from .llm import LLMClient
from .llm_logging import append_llm_call_log


def _equity_curve_sample(ledger: list[dict[str, Any]], starting_equity: float, points: int = 50) -> list[dict[str, Any]]:
    curve = [starting_equity]
    for trade in ledger:
        curve.append(curve[-1] + float(trade["pnl"]))
    samples: list[dict[str, Any]] = []
    if len(curve) == 1:
        for idx in range(points):
            samples.append({"sample_index": idx, "curve_index": 0, "equity": round(curve[0], 6)})
        return samples
    for idx in range(points):
        curve_index = round(idx * (len(curve) - 1) / (points - 1))
        samples.append({"sample_index": idx, "curve_index": curve_index, "equity": round(curve[curve_index], 6)})
    return samples


def _ledger_summary_stats(ledger: list[dict[str, Any]]) -> dict[str, Any]:
    pnls = [float(item["pnl"]) for item in ledger]
    returns = [float(item.get("return_pct", 0.0)) for item in ledger]
    durations = []
    exit_reason_counts: dict[str, int] = {}
    for item in ledger:
        entry_time = item["entry_time"]
        exit_time = item["exit_time"]
        duration_minutes = max((datetime.fromisoformat(exit_time) - datetime.fromisoformat(entry_time)).total_seconds() / 60.0, 0.0)
        durations.append(duration_minutes)
        exit_reason = str(item.get("exit_reason", "unknown"))
        exit_reason_counts[exit_reason] = exit_reason_counts.get(exit_reason, 0) + 1
    winning = [value for value in pnls if value > 0]
    losing = [value for value in pnls if value < 0]
    return {
        "trade_count": len(ledger),
        "total_pnl": round(sum(pnls), 6),
        "average_pnl": round(sum(pnls) / len(pnls), 6) if pnls else 0.0,
        "median_pnl": round(statistics.median(pnls), 6) if pnls else 0.0,
        "pnl_std_dev": round(statistics.pstdev(pnls), 6) if len(pnls) >= 2 else 0.0,
        "average_return_pct": round(sum(returns) / len(returns), 6) if returns else 0.0,
        "average_duration_minutes": round(sum(durations) / len(durations), 6) if durations else 0.0,
        "average_win_pnl": round(sum(winning) / len(winning), 6) if winning else 0.0,
        "average_loss_pnl": round(sum(losing) / len(losing), 6) if losing else 0.0,
        "best_trade_pnl": round(max(pnls), 6) if pnls else 0.0,
        "worst_trade_pnl": round(min(pnls), 6) if pnls else 0.0,
        "exit_reason_counts": exit_reason_counts,
    }


def critique_prompt(
    strategy: dict[str, Any],
    spec: dict[str, Any],
    metrics: dict[str, Any],
    ledger_summary_stats: dict[str, Any],
    equity_curve_50: list[dict[str, Any]],
    assumptions: list[str],
) -> str:
    return (
        "You are writing a Stage 2 critique for a trading strategy backtest.\n"
        "Do not recompute backtest math. Use the provided deterministic metrics and summaries exactly as given.\n"
        "Critique the strategy on:\n"
        "- overfitting risk\n"
        "- market regime dependence\n"
        "- sensitivity to assumptions\n"
        "- execution realism\n"
        "- likely failure modes\n"
        "- whether the result appears robust or fragile\n"
        "If the strategy uses martingale or loss-escalation sizing, explicitly address:\n"
        "- ruin risk\n"
        "- path dependency\n"
        "- drawdown acceleration\n"
        "- why a high win rate may still be misleading\n"
        "If martingale or loss escalation is present, explicitly label the strategy high risk.\n"
        "Keep the critique analytical, concise, and responsible.\n\n"
        f"Original strategy text:\n{strategy['description']}\n\n"
        f"Formal JSON spec:\n{json.dumps(spec, indent=2)}\n\n"
        f"Metric summary:\n{json.dumps(metrics, indent=2)}\n\n"
        f"Per-trade ledger summary statistics:\n{json.dumps(ledger_summary_stats, indent=2)}\n\n"
        f"Equity curve sampled at 50 points:\n{json.dumps(equity_curve_50, indent=2)}\n\n"
        f"Documented assumptions:\n{json.dumps(assumptions, indent=2)}\n"
    )


def _mock_critique(
    strategy: dict[str, Any],
    spec: dict[str, Any],
    metrics: dict[str, Any],
    ledger_summary_stats: dict[str, Any],
    assumptions: list[str],
) -> str:
    lines: list[str] = []
    lines.append(f"Strategy {strategy['id']} critique")
    lines.append(f"- Overfitting risk: the evidence base is limited to {metrics['number_of_trades']} trades, so any apparent edge may be unstable if market structure shifts or if the sample is not representative.")
    lines.append(f"- Market regime dependence: the result likely depends on the specific volatility and intraday behavior captured in the test window, and the ledger summary shows exit behavior concentrated in {json.dumps(ledger_summary_stats['exit_reason_counts'])}.")
    lines.append(f"- Sensitivity to assumptions: the backtest relies on documented assumptions such as {assumptions[0] if assumptions else 'explicit execution rules'}, and different choices could materially alter entries, exits, and exposure.")
    lines.append("- Execution realism: the deterministic engine ignores transaction costs, slippage, latency, spread expansion, and order rejection risk, so realized performance would likely be worse live.")
    lines.append(f"- Likely failure modes: adverse trend persistence, gaps through intended exits, and changes in session behavior could increase drawdown beyond the historical maximum of {metrics['max_drawdown']}.")
    lines.append("- Robustness judgment: this result should be treated as fragile until it survives out-of-sample testing, cost modeling, and parameter sensitivity checks.")
    if "double after each loss" in (spec.get("position_sizing_rule") or "").lower():
        lines.append("- High risk warning: this is a martingale or loss-escalation strategy and should be treated as high risk.")
        lines.append("- Ruin risk: a sufficiently long loss streak can force stake growth faster than capital can safely absorb, even if the stopping rule looks conservative.")
        lines.append("- Path dependency: outcome quality depends heavily on the exact sequencing of wins and losses rather than just the average hit rate.")
        lines.append("- Drawdown acceleration: each consecutive loss increases the next stake, so drawdown can expand non-linearly and overwhelm prior small gains.")
        lines.append(f"- Why win rate may mislead: even if the win rate looks acceptable at {metrics['win_rate']}, one clustered losing streak can erase many small wins because downside size grows with each loss.")
    return "\n".join(lines)


def critique_strategies(
    strategies: list[dict[str, Any]],
    specs: dict[str, dict[str, Any]],
    metrics_by_strategy: dict[str, dict[str, Any]],
    ledgers: dict[str, list[dict[str, Any]]],
    backtest_assumptions: dict[str, list[str]],
    output_dir: Path,
    llm_client: LLMClient,
) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    llm_dir = output_dir / "llm" / "critique"
    critique_dir = output_dir / "critiques"
    for strategy in strategies:
        sid = str(strategy["id"])
        metrics = metrics_by_strategy[sid]
        ledger = ledgers[sid]
        assumptions = backtest_assumptions.get(sid, [])
        ledger_summary_stats = _ledger_summary_stats(ledger)
        equity_curve_50 = _equity_curve_sample(ledger, float(metrics["starting_equity"]), 50)
        prompt = critique_prompt(strategy, specs[sid], metrics, ledger_summary_stats, equity_curve_50, assumptions)
        response = llm_client.complete_text(prompt)
        write_text(llm_dir / f"{sid}_prompt.txt", prompt)
        if response.provider == "mock":
            content = _mock_critique(strategy, specs[sid], metrics, ledger_summary_stats, assumptions)
        else:
            content = response.content
        write_text(llm_dir / f"{sid}_response.txt", content)
        payload = {
            "strategy_id": sid,
            "provider": response.provider,
            "model": response.model,
            "ledger_summary_statistics": ledger_summary_stats,
            "equity_curve_sample_50": equity_curve_50,
            "documented_assumptions": assumptions,
            "critique": content,
        }
        write_json(critique_dir / f"{sid}.json", payload)
        append_llm_call_log(
            output_dir=output_dir,
            stage="critique",
            strategy_id=sid,
            provider=response.provider,
            model=response.model,
            prompt=prompt,
            input_artifacts=[
                str(output_dir / "specs" / f"{sid}.json"),
                str(output_dir / "metrics.json"),
                str(output_dir / "ledgers" / f"{sid}.csv"),
                str(output_dir / "backtest_assumptions.json"),
            ],
            output_artifact=str(output_dir / "critiques" / f"{sid}.json"),
        )
        results[sid] = payload
    write_json(output_dir / "critiques.json", results)
    return results

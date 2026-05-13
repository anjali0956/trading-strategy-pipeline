from __future__ import annotations

from typing import Any


def build_report(
    strategies: list[dict[str, Any]],
    specs: dict[str, dict[str, Any]],
    metrics_by_strategy: dict[str, dict[str, Any]],
    critiques: dict[str, dict[str, Any]],
    robustness_by_strategy: dict[str, dict[str, Any]],
) -> str:
    lines: list[str] = ["# Strategy Pipeline Report", "", "This report is analysis tooling only and is not financial advice.", ""]
    for strategy in strategies:
        sid = str(strategy["id"])
        metrics = metrics_by_strategy[sid]
        lines.append(f"## {sid} - {strategy['name']}")
        lines.append("")
        lines.append(f"- Instrument: {specs[sid]['instrument']}")
        lines.append(f"- Timeframe: {specs[sid]['timeframe']}")
        lines.append(f"- Data source: {specs[sid]['data_source']}")
        lines.append(f"- Trades: {metrics['number_of_trades']}")
        lines.append(f"- Total PnL: {metrics['total_pnl']}")
        lines.append(f"- Total return: {metrics['total_return']}")
        lines.append(f"- Win rate: {metrics['win_rate']}")
        lines.append(f"- Max drawdown: {metrics['max_drawdown']}")
        lines.append(f"- Robustness stress PnL delta: {robustness_by_strategy[sid]['stress_pnl_delta']}")
        lines.append("")
        lines.append("### Explicit Ambiguities")
        for item in specs[sid]["explicit_ambiguities"]:
            lines.append(f"- {item['ambiguity']} Assumption used: {item['assumption_used_for_backtest']} Impact: {item['impact_if_different']}")
        lines.append("")
        lines.append("### Critique")
        lines.append(critiques[sid]["critique"])
        if "double after each loss" in specs[sid]["position_sizing_rule"].lower():
            lines.append("High-risk warning: this martingale-style strategy has loss-escalation behavior and should be treated as high risk.")
        lines.append("")
    return "\n".join(lines)

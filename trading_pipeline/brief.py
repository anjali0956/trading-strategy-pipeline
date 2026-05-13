from __future__ import annotations

from typing import Any


def _risk_adjusted_score(metrics: dict[str, Any], walk_forward_label: str) -> float:
    total_return = float(metrics["total_return"])
    max_drawdown = float(metrics["max_drawdown"])
    sharpe = float(metrics["annualised_sharpe_ratio"])
    exposure = float(metrics["exposure_percentage"])
    score = total_return * 1000.0
    score += sharpe * 0.1
    score -= max_drawdown * 2.0
    score -= exposure * 0.1
    if walk_forward_label == "stable":
        score += 1.0
    elif walk_forward_label == "unstable":
        score -= 1.0
    elif walk_forward_label == "degrading":
        score -= 1.5
    elif walk_forward_label == "insufficient_data":
        score -= 2.0
    return score


def build_comparative_brief(
    strategies: list[dict[str, Any]],
    specs: dict[str, dict[str, Any]],
    metrics_by_strategy: dict[str, dict[str, Any]],
    walk_forward: dict[str, Any],
    parameter_sensitivity: dict[str, Any],
    critiques: dict[str, dict[str, Any]],
) -> str:
    ranked = []
    for strategy in strategies:
        sid = str(strategy["id"])
        score = _risk_adjusted_score(metrics_by_strategy[sid], walk_forward.get(sid, {}).get("classification", "insufficient_data"))
        ranked.append((sid, strategy["name"], score))
    ranked.sort(key=lambda item: item[2], reverse=True)

    strongest = ranked[0]
    weakest = ranked[-1]
    lines: list[str] = ["# Comparative Brief", ""]
    lines.append("This document is analysis tooling only and is not financial advice.")
    lines.append("")
    lines.append("## Ranking")
    for idx, (sid, name, score) in enumerate(ranked, start=1):
        lines.append(f"{idx}. {sid} - {name} (risk-adjusted score: {round(score, 4)})")
    lines.append("")
    lines.append(f"Strongest strategy: {strongest[0]} - {strongest[1]}.")
    lines.append(f"Weakest strategy: {weakest[0]} - {weakest[1]}.")
    lines.append("")
    lines.append("## Risk-Adjusted Reasoning")
    for sid, name, _score in ranked:
        metrics = metrics_by_strategy[sid]
        wf_label = walk_forward.get(sid, {}).get("classification", "insufficient_data")
        sensitivity_note = "not run"
        if sid in parameter_sensitivity:
            sensitivity_note = parameter_sensitivity[sid]["interpretation"]["text"]
        lines.append(
            f"- {sid} - {name}: total return {metrics['total_return']}, max drawdown {metrics['max_drawdown']}, Sharpe {metrics['annualised_sharpe_ratio']}, walk-forward label {wf_label}. Sensitivity read: {sensitivity_note}"
        )
    lines.append("")
    lines.append("## Warnings")
    lines.append("Robustness warning: backtests are assumption-sensitive, cost-free, and should be treated as fragile unless they survive out-of-sample and stress testing.")
    lines.append("Retail-reader warning: small-sample backtests can look convincing while still failing in live conditions due to slippage, spreads, missed fills, and changing regimes.")
    for strategy in strategies:
        sid = str(strategy["id"])
        if "double after each loss" in specs[sid]["position_sizing_rule"].lower():
            lines.append(f"Explicit high-risk warning for martingale-style strategy {sid}: the loss-escalation design is path dependent, accelerates drawdowns, and can create ruin risk despite superficially acceptable win rates.")
    return "\n".join(lines) + "\n"

from __future__ import annotations

import math
from datetime import datetime
from typing import Any


def _safe_mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _safe_std(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = _safe_mean(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(variance)


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _annualization_factor(data_rows: list[dict[str, Any]]) -> float:
    if len(data_rows) < 2:
        return 1.0
    start = _parse_dt(data_rows[0]["timestamp"])
    end = _parse_dt(data_rows[-1]["timestamp"])
    elapsed_seconds = max((end - start).total_seconds(), 1.0)
    bars_per_year = (365.0 * 24.0 * 60.0 * 60.0) / elapsed_seconds * max(len(data_rows) - 1, 1)
    return math.sqrt(bars_per_year)


def _duration_minutes(entry_time: str, exit_time: str) -> float:
    return max((_parse_dt(exit_time) - _parse_dt(entry_time)).total_seconds() / 60.0, 0.0)


def _exposure_percentage(ledger: list[dict[str, Any]], data_rows: list[dict[str, Any]]) -> float:
    if not ledger or len(data_rows) < 2:
        return 0.0
    data_start = _parse_dt(data_rows[0]["timestamp"])
    data_end = _parse_dt(data_rows[-1]["timestamp"])
    total_window_seconds = max((data_end - data_start).total_seconds(), 1.0)
    exposure_seconds = sum(
        max((_parse_dt(item["exit_time"]) - _parse_dt(item["entry_time"])).total_seconds(), 0.0)
        for item in ledger
    )
    return exposure_seconds / total_window_seconds


def _largest_losing_streak(pnls: list[float]) -> int:
    streak = 0
    longest = 0
    for pnl in pnls:
        if pnl < 0:
            streak += 1
            longest = max(longest, streak)
        else:
            streak = 0
    return longest


def _reconciliation_check(ledger: list[dict[str, Any]], metrics: dict[str, Any], tolerance: float = 1e-6) -> dict[str, Any]:
    ledger_trade_count = len(ledger)
    ledger_total_pnl = sum(float(item["pnl"]) for item in ledger)
    ledger_win_rate = (sum(1 for item in ledger if float(item["pnl"]) > 0) / ledger_trade_count) if ledger_trade_count else 0.0
    checks = {
        "trade_count_matches": ledger_trade_count == metrics["number_of_trades"],
        "total_pnl_matches": abs(ledger_total_pnl - metrics["total_pnl"]) <= tolerance,
        "win_rate_matches": abs(ledger_win_rate - metrics["win_rate"]) <= tolerance,
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "ledger_trade_count": ledger_trade_count,
        "ledger_total_pnl": round(ledger_total_pnl, 6),
        "ledger_win_rate": round(ledger_win_rate, 6),
    }


def compute_metrics(
    ledger: list[dict[str, Any]],
    data_rows: list[dict[str, Any]],
    starting_equity: float = 10000.0,
) -> dict[str, Any]:
    pnls = [float(item["pnl"]) for item in ledger]
    equity = starting_equity
    equity_curve = [equity]
    trade_returns: list[float] = []
    wins = 0
    gross_profit = 0.0
    gross_loss = 0.0

    for item in ledger:
        pnl = float(item["pnl"])
        trade_return = float(item.get("return_pct", 0.0))
        trade_returns.append(trade_return)
        equity += pnl
        equity_curve.append(equity)
        if pnl > 0:
            wins += 1
            gross_profit += pnl
        elif pnl < 0:
            gross_loss += abs(pnl)

    peak = equity_curve[0]
    max_drawdown = 0.0
    for value in equity_curve:
        peak = max(peak, value)
        max_drawdown = max(max_drawdown, peak - value)

    avg_return = _safe_mean(trade_returns)
    std_return = _safe_std(trade_returns)
    downside = [value for value in trade_returns if value < 0]
    downside_std = _safe_std(downside) if len(downside) >= 2 else 0.0
    annualizer = _annualization_factor(data_rows)

    sharpe = (avg_return / std_return * annualizer) if std_return > 0 else 0.0
    sortino = (avg_return / downside_std * annualizer) if downside_std > 0 else 0.0
    total_return = (equity - starting_equity) / starting_equity if starting_equity else 0.0
    win_rate = wins / len(pnls) if pnls else 0.0
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else float("inf") if gross_profit > 0 else 0.0
    durations = [_duration_minutes(item["entry_time"], item["exit_time"]) for item in ledger]

    metrics = {
        "starting_equity": round(starting_equity, 6),
        "ending_equity": round(equity, 6),
        "total_pnl": round(sum(pnls), 6),
        "total_return": round(total_return, 6),
        "win_rate": round(win_rate, 6),
        "profit_factor": "inf" if profit_factor == float("inf") else round(profit_factor, 6),
        "max_drawdown": round(max_drawdown, 6),
        "annualised_sharpe_ratio": round(sharpe, 6),
        "sortino_ratio": round(sortino, 6),
        "average_trade_duration_minutes": round(_safe_mean(durations), 6),
        "exposure_percentage": round(_exposure_percentage(ledger, data_rows), 6),
        "number_of_trades": len(pnls),
        "largest_losing_streak": _largest_losing_streak(pnls),
        "gross_profit": round(gross_profit, 6),
        "gross_loss": round(gross_loss, 6),
        "average_trade_return": round(avg_return, 6),
        "annualization_basis_bars_per_year_sqrt": round(annualizer, 6),
    }
    metrics["reconciliation"] = _reconciliation_check(ledger, metrics)
    return metrics

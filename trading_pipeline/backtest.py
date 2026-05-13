from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .data import load_ohlcv
from .indicators import compute_rsi


LONDON = timezone(timedelta(hours=0), name="Europe/London_fixed")
NEW_YORK = timezone(timedelta(hours=-5), name="America/New_York_fixed")


@dataclass
class BacktestResult:
    strategy_id: str
    ledger: list[dict[str, Any]]
    summary: dict[str, Any]
    assumptions: list[str]


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _group_by_day(rows: list[dict[str, Any]], tz: timezone) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        local_dt = _parse_timestamp(row["timestamp"]).astimezone(tz)
        key = local_dt.date().isoformat()
        grouped.setdefault(key, []).append({**row, "_local_dt": local_dt})
    return grouped


def _trade_row(
    strategy_id: str,
    entry_time: str,
    exit_time: str,
    direction: str,
    entry_price: float,
    exit_price: float,
    size: float,
    pnl: float,
    exit_reason: str,
    **extras: Any,
) -> dict[str, Any]:
    basis = abs(entry_price * size)
    return_pct = (pnl / basis) if basis > 0 else 0.0
    row = {
        "strategy_id": strategy_id,
        "entry_time": entry_time,
        "exit_time": exit_time,
        "direction": direction,
        "entry_price": round(entry_price, 6),
        "exit_price": round(exit_price, 6),
        "size": round(size, 6),
        "pnl": round(pnl, 6),
        "return_pct": round(return_pct, 6),
        "exit_reason": exit_reason,
    }
    row.update(extras)
    return row


def _strategy_kind(spec: dict[str, Any]) -> str:
    instrument = str(spec.get("instrument", "")).upper()
    sizing = str(spec.get("position_sizing_rule", "")).lower()
    if instrument == "EURUSD=X":
        return "london_breakout"
    if instrument == "QQQ":
        return "rsi_mean_reversion"
    if "double after each loss" in sizing or "martingale" in sizing:
        return "martingale"
    raise ValueError(f"Unsupported strategy spec for backtest routing: {spec.get('strategy_id')}")


def backtest_strategy(spec: dict[str, Any], csv_path: str) -> BacktestResult:
    rows = load_ohlcv(Path(csv_path))
    return backtest_rows(spec, rows)


def backtest_rows(spec: dict[str, Any], rows: list[dict[str, Any]]) -> BacktestResult:
    kind = _strategy_kind(spec)
    if kind == "london_breakout":
        return _backtest_london_breakout(spec, rows)
    if kind == "rsi_mean_reversion":
        return _backtest_rsi_mean_reversion(spec, rows)
    return _backtest_martingale(spec, rows)


def _backtest_london_breakout(spec: dict[str, Any], rows: list[dict[str, Any]]) -> BacktestResult:
    strategy_id = str(spec["strategy_id"])
    pip_size = 0.0001
    overrides = spec.get("parameter_overrides", {})
    breakout_threshold_pips = float(overrides.get("breakout_threshold_pips", 5.0))
    breakout_offset = breakout_threshold_pips * pip_size
    grouped = _group_by_day(rows, LONDON)
    ledger: list[dict[str, Any]] = []
    equity = 0.0
    assumptions = [
        "Session filter: use fixed London timezone offset and skip Wednesdays.",
        "Breakout entry is evaluated after the 08:00-09:00 London range completes.",
        f"Breakout threshold override for this run: {breakout_threshold_pips} pips.",
        "If both long and short breakout thresholds are touched within the same bar, choose the adverse direction ordering conservatively by evaluating long threshold first for high-touch and short threshold second for low-touch based on bar extremes only.",
        "If both stop-loss and take-profit are touched in the same bar, assume the stop-loss is hit first unless the strategy explicitly defines otherwise.",
        "End-of-day exit: force flat on the last bar before the fixed 21:00 London cutoff.",
        "Position sizing: one unit per trade.",
    ]

    for day, bars in grouped.items():
        weekday = bars[0]["_local_dt"].weekday()
        if weekday == 2:
            continue
        range_bars = [bar for bar in bars if bar["_local_dt"].hour == 8]
        trade_bars = [bar for bar in bars if 9 <= bar["_local_dt"].hour < 21]
        if not range_bars or not trade_bars:
            continue

        range_high = max(bar["high"] for bar in range_bars)
        range_low = min(bar["low"] for bar in range_bars)
        long_entry = range_high + breakout_offset
        short_entry = range_low - breakout_offset
        chosen_side = None
        chosen_bar = None
        chosen_entry = None

        for bar in trade_bars:
            long_touched = bar["high"] >= long_entry
            short_touched = bar["low"] <= short_entry
            if long_touched:
                chosen_side = "long"
                chosen_bar = bar
                chosen_entry = long_entry
                break
            if short_touched:
                chosen_side = "short"
                chosen_bar = bar
                chosen_entry = short_entry
                break

        if not chosen_side or not chosen_bar or chosen_entry is None:
            continue

        stop = range_low if chosen_side == "long" else range_high
        risk = abs(chosen_entry - stop)
        if risk <= 0:
            continue
        target = chosen_entry + (1.5 * risk) if chosen_side == "long" else chosen_entry - (1.5 * risk)
        exit_price = trade_bars[-1]["close"]
        exit_reason = "end_of_day"
        exit_time = trade_bars[-1]["timestamp"]
        start_idx = trade_bars.index(chosen_bar)

        for bar in trade_bars[start_idx:]:
            if chosen_side == "long":
                stop_touched = bar["low"] <= stop
                target_touched = bar["high"] >= target
                if stop_touched:
                    exit_price = stop
                    exit_reason = "stop_loss"
                    exit_time = bar["timestamp"]
                    break
                if target_touched:
                    exit_price = target
                    exit_reason = "take_profit"
                    exit_time = bar["timestamp"]
                    break
            else:
                stop_touched = bar["high"] >= stop
                target_touched = bar["low"] <= target
                if stop_touched:
                    exit_price = stop
                    exit_reason = "stop_loss"
                    exit_time = bar["timestamp"]
                    break
                if target_touched:
                    exit_price = target
                    exit_reason = "take_profit"
                    exit_time = bar["timestamp"]
                    break

        pnl = (exit_price - chosen_entry) if chosen_side == "long" else (chosen_entry - exit_price)
        equity += pnl
        ledger.append(
            _trade_row(
                strategy_id=strategy_id,
                entry_time=chosen_bar["timestamp"],
                exit_time=exit_time,
                direction=chosen_side,
                entry_price=chosen_entry,
                exit_price=exit_price,
                size=1.0,
                pnl=pnl,
                exit_reason=exit_reason,
                stop_price=round(stop, 6),
                target_price=round(target, 6),
                equity_after_trade=round(equity, 6),
                intrabar_ordering_assumption="stop_before_target",
            )
        )

    return BacktestResult(
        strategy_id=strategy_id,
        ledger=ledger,
        summary={"trade_count": len(ledger), "engine": "deterministic_rule_engine"},
        assumptions=assumptions,
    )


def _backtest_rsi_mean_reversion(spec: dict[str, Any], rows: list[dict[str, Any]]) -> BacktestResult:
    strategy_id = str(spec["strategy_id"])
    overrides = spec.get("parameter_overrides", {})
    rsi_entry_threshold = float(overrides.get("rsi_entry_threshold", 25.0))
    rsi_add_threshold = float(overrides.get("rsi_add_threshold", max(rsi_entry_threshold - 5.0, 1.0)))
    grouped = _group_by_day(rows, NEW_YORK)
    ledger: list[dict[str, Any]] = []
    equity = 0.0
    assumptions = [
        "Session filter: use regular-hours bars only and block new entries in the last 30 minutes.",
        "Indicator timing: evaluate RSI(14) on completed 15-minute bar closes only.",
        f"Partial entry handling: enter 0.5 size below RSI {rsi_entry_threshold} and add remaining 0.5 size below RSI {rsi_add_threshold}.",
        "End-of-day exit: close any open position on the final tradable regular-hours bar.",
        "Position sizing: normalized full size equals 1.0 units.",
    ]

    for day, bars in grouped.items():
        session_bars = [
            bar
            for bar in bars
            if (bar["_local_dt"].hour > 9 or (bar["_local_dt"].hour == 9 and bar["_local_dt"].minute >= 30))
            and bar["_local_dt"].hour < 16
        ]
        if len(session_bars) < 20:
            continue

        closes = [bar["close"] for bar in session_bars]
        rsis = compute_rsi(closes, 14)
        position_size = 0.0
        notional_cost = 0.0
        entry_time = None
        completed_trade_for_day = False
        last_tradable_idx = len(session_bars) - 2

        for idx, bar in enumerate(session_bars):
            if completed_trade_for_day:
                break
            rsi = rsis[idx]
            if rsi is None:
                continue
            local_dt = bar["_local_dt"]
            in_last_30m = local_dt.hour == 15 and local_dt.minute >= 30

            if position_size == 0.0 and not in_last_30m and rsi < rsi_entry_threshold:
                position_size = 0.5
                notional_cost = 0.5 * bar["close"]
                entry_time = bar["timestamp"]
                continue

            if position_size == 0.5 and not in_last_30m and rsi < rsi_add_threshold:
                position_size = 1.0
                notional_cost += 0.5 * bar["close"]
                continue

            if position_size > 0.0 and rsi >= 50:
                avg_entry = notional_cost / position_size
                pnl = position_size * (bar["close"] - avg_entry)
                equity += pnl
                ledger.append(
                    _trade_row(
                        strategy_id=strategy_id,
                        entry_time=entry_time or bar["timestamp"],
                        exit_time=bar["timestamp"],
                        direction="long",
                        entry_price=avg_entry,
                        exit_price=bar["close"],
                        size=position_size,
                        pnl=pnl,
                        exit_reason="rsi_50",
                        equity_after_trade=round(equity, 6),
                        partial_entry=True,
                    )
                )
                completed_trade_for_day = True
                continue

            if position_size > 0.0 and idx == last_tradable_idx:
                avg_entry = notional_cost / position_size
                pnl = position_size * (bar["close"] - avg_entry)
                equity += pnl
                ledger.append(
                    _trade_row(
                        strategy_id=strategy_id,
                        entry_time=entry_time or bar["timestamp"],
                        exit_time=bar["timestamp"],
                        direction="long",
                        entry_price=avg_entry,
                        exit_price=bar["close"],
                        size=position_size,
                        pnl=pnl,
                        exit_reason="end_of_day",
                        equity_after_trade=round(equity, 6),
                        partial_entry=True,
                    )
                )
                completed_trade_for_day = True

    return BacktestResult(
        strategy_id=strategy_id,
        ledger=ledger,
        summary={"trade_count": len(ledger), "engine": "deterministic_rule_engine"},
        assumptions=assumptions,
    )


def _backtest_martingale(spec: dict[str, Any], rows: list[dict[str, Any]]) -> BacktestResult:
    strategy_id = str(spec["strategy_id"])
    starting_equity = 1000.0
    equity = starting_equity
    peak_equity = starting_equity
    max_drawdown_stop = 200.0
    trade_limit = 50
    current_stake = 1.0
    ledger: list[dict[str, Any]] = []
    assumptions = [
        "Outcome model: each 1-minute close-to-close move settles one binary UP prediction.",
        "Position sizing: start at $1, double after each loss, reset to $1 after each win.",
        "Maximum drawdown stop: halt immediately after a trade causes drawdown to exceed $200.",
        "Maximum trade count stop: halt after 50 trades even if drawdown limit is not hit.",
        "No stop-loss or take-profit exists within a trade because each one-bar contract settles at the next bar.",
    ]

    for idx in range(min(trade_limit, len(rows) - 1)):
        entry_price = rows[idx]["close"]
        exit_price = rows[idx + 1]["close"]
        won = exit_price > entry_price
        pnl = current_stake if won else -current_stake
        equity += pnl
        peak_equity = max(peak_equity, equity)
        drawdown = peak_equity - equity
        exit_reason = "win_reset" if won else "loss_double"
        if drawdown > max_drawdown_stop:
            exit_reason = "max_drawdown_stop"
        elif idx + 1 >= trade_limit:
            exit_reason = "max_trade_count_stop"

        ledger.append(
            _trade_row(
                strategy_id=strategy_id,
                entry_time=rows[idx]["timestamp"],
                exit_time=rows[idx + 1]["timestamp"],
                direction="up",
                entry_price=entry_price,
                exit_price=exit_price,
                size=current_stake,
                pnl=pnl,
                exit_reason=exit_reason,
                equity_after_trade=round(equity, 6),
                drawdown_after_trade=round(drawdown, 6),
                martingale_step=idx + 1,
            )
        )

        if drawdown > max_drawdown_stop:
            break
        current_stake = 1.0 if won else current_stake * 2.0

    return BacktestResult(
        strategy_id=strategy_id,
        ledger=ledger,
        summary={
            "trade_count": len(ledger),
            "engine": "deterministic_rule_engine",
            "starting_equity": starting_equity,
            "ending_equity": round(equity, 6),
            "max_drawdown_stop": max_drawdown_stop,
            "max_trade_count_stop": trade_limit,
        },
        assumptions=assumptions,
    )

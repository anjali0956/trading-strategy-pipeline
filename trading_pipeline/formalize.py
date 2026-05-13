from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .io_utils import write_json, write_text
from .llm import LLMClient
from .llm_logging import append_llm_call_log
from .schema import SPEC_SCHEMA


def formalization_prompt(strategy: dict[str, Any]) -> str:
    schema_text = json.dumps(SPEC_SCHEMA, indent=2)
    return (
        "Convert the informal trading strategy below into a strict JSON strategy specification.\n"
        "Return JSON only.\n"
        "Use the original strategy text exactly as provided in the section below.\n"
        "Preserve ambiguity rather than silently resolving it.\n"
        "Do not compute performance, discuss returns, or make profitability claims.\n"
        "The explicit_ambiguities field is mandatory and must contain at least 3 substantive ambiguities.\n\n"
        "Required JSON schema:\n"
        f"{schema_text}\n\n"
        "Original strategy text:\n"
        f"{strategy['description']}"
    )


def _mock_spec(strategy: dict[str, Any], data_source: str) -> dict[str, Any]:
    sid = str(strategy["id"])
    text = strategy["description"]
    if "EURUSD" in text.upper():
        return {
            "strategy_id": sid,
            "instrument": "EURUSD=X",
            "timeframe": "15m bars used to approximate London-open logic",
            "data_source": data_source,
            "entry_conditions": [
                {
                    "condition_id": "range_break_long",
                    "expression": "After the 08:00-09:00 London range is fixed, go long when price trades 5 pips above the range high.",
                    "indicators_required": ["session range high", "pip offset"],
                },
                {
                    "condition_id": "range_break_short",
                    "expression": "After the 08:00-09:00 London range is fixed, go short when price trades 5 pips below the range low.",
                    "indicators_required": ["session range low", "pip offset"],
                },
            ],
            "exit_conditions": [
                {"condition_id": "stop_loss", "expression": "Exit long at the range low or short at the range high."},
                {"condition_id": "take_profit", "expression": "Exit at 1.5 times initial risk from entry."},
                {"condition_id": "session_cutoff", "expression": "Close any open position before the assumed New York close cutoff."},
            ],
            "position_sizing_rule": "Risk a fixed 1 unit of notional per trade for deterministic backtests.",
            "stop_loss_rule": "For long trades stop at first-hour low; for short trades stop at first-hour high.",
            "take_profit_rule": "Target equals 1.5 times the initial stop distance.",
            "session_filters": ["Use London local time", "Skip all Wednesdays", "Allow at most one breakout direction per day"],
            "risk_controls": ["One concurrent position maximum", "Force flat before New York close", "Do not enter before the first hour range is complete"],
            "explicit_ambiguities": [
                {
                    "ambiguity": "The phrase 'first hour after 8am London' does not state whether the range is 08:00-08:59 or begins after 08:00 and ends at 09:00.",
                    "assumption_used_for_backtest": "Use the 08:00-09:00 London time window and trade breakouts only after 09:00.",
                    "impact_if_different": "A different range window changes both breakout levels and trade frequency, which can materially change PnL.",
                },
                {
                    "ambiguity": "The text says to close everything before New York close but does not define the exact clock time or whether broker session close is intended.",
                    "assumption_used_for_backtest": "Force flat at 21:00 Europe/London as a deterministic proxy for before New York cash close.",
                    "impact_if_different": "Earlier or later forced exits change holding time and whether targets or stops are reached intraday.",
                },
                {
                    "ambiguity": "The strategy does not say how to resolve cases where both breakout levels are touched on the same bar or day.",
                    "assumption_used_for_backtest": "Take only the first threshold touched after the range completes and ignore the opposite side for that day.",
                    "impact_if_different": "Allowing both sides or choosing a different intrabar priority can reverse the daily outcome.",
                },
            ],
        }
    if "QQQ" in text.upper():
        return {
            "strategy_id": sid,
            "instrument": "QQQ",
            "timeframe": "15m",
            "data_source": data_source,
            "entry_conditions": [
                {
                    "condition_id": "initial_scale_in",
                    "expression": "Buy half size when RSI(14) drops below 25, provided it is not in the last 30 minutes of the session.",
                    "indicators_required": ["RSI(14)"],
                },
                {
                    "condition_id": "add_second_half",
                    "expression": "Add the remaining half when RSI(14) drops below 20 while a half-size long is already open.",
                    "indicators_required": ["RSI(14)"],
                },
            ],
            "exit_conditions": [
                {"condition_id": "mean_reversion_exit", "expression": "Exit the full long position when RSI(14) reaches 50 or higher."},
                {"condition_id": "session_exit", "expression": "Exit the full position at the final tradable bar of the day if RSI 50 has not been reached."},
            ],
            "position_sizing_rule": "Use one unit of capital per full trade, entered in two equal 0.5-unit tranches.",
            "stop_loss_rule": None,
            "take_profit_rule": None,
            "session_filters": ["No short trades", "No new entries in the last 30 minutes of the session", "Use regular US trading hours only"],
            "risk_controls": ["Maximum full exposure is 1 unit", "End-of-day flat rule", "Do not pyramid beyond the second half-size entry"],
            "explicit_ambiguities": [
                {
                    "ambiguity": "The strategy does not say whether RSI thresholds are triggered intrabar or only on bar close.",
                    "assumption_used_for_backtest": "Evaluate RSI and entries using completed 15-minute bar closes only.",
                    "impact_if_different": "Intrabar triggering would usually increase entry frequency and alter average fill prices.",
                },
                {
                    "ambiguity": "The phrase 'end of day' does not specify whether to exit on the last regular session bar, the official closing print, or any extended-hours bar.",
                    "assumption_used_for_backtest": "Exit on the final regular-hours 15-minute bar ending at 16:00 New York time.",
                    "impact_if_different": "A different exit cutoff changes exposure to late-session reversals and closing gaps.",
                },
                {
                    "ambiguity": "The text says 'buy half position' without defining portfolio notional, share rounding, or whether a new trade may begin immediately after an exit on the same day.",
                    "assumption_used_for_backtest": "Use a normalized 1.0-unit position split into two 0.5-unit tranches and allow at most one completed trade cycle per day.",
                    "impact_if_different": "Different sizing or same-day re-entry rules materially change turnover, slippage sensitivity, and returns.",
                },
            ],
        }
    return {
        "strategy_id": sid,
        "instrument": "VOLATILITY_75_SYNTHETIC",
        "timeframe": "1m tick-equivalent bars",
        "data_source": data_source,
        "entry_conditions": [
            {
                "condition_id": "binary_up_bet",
                "expression": "Enter a long-direction binary bet on the next 1-minute move with the current martingale stake.",
                "indicators_required": [],
            }
        ],
        "exit_conditions": [
            {"condition_id": "win_reset", "expression": "After a winning trade, reset the stake to $1 and continue if session controls still allow."},
            {"condition_id": "loss_double", "expression": "After a losing trade, double the stake for the next bet if risk controls have not stopped the session."},
            {"condition_id": "session_stop", "expression": "Stop the session when drawdown exceeds $200 or after 50 trades, whichever happens first."},
        ],
        "position_sizing_rule": "Start at $1 and double after each loss; reset to $1 after each win.",
        "stop_loss_rule": None,
        "take_profit_rule": None,
        "session_filters": ["One bet per tick-equivalent 1-minute step", "Long direction only"],
        "risk_controls": ["Stop after 50 trades", "Stop if drawdown is greater than $200", "Reset stake after every win"],
        "explicit_ambiguities": [
            {
                "ambiguity": "The description mixes tick-style contract language with a 1-minute timeframe and does not define the exact event that settles a bet.",
                "assumption_used_for_backtest": "Treat each 1-minute close-to-close movement as one tick-equivalent binary outcome.",
                "impact_if_different": "Using true ticks instead of 1-minute steps changes both win rate distribution and the pace of drawdown.",
            },
            {
                "ambiguity": "The payout model is not stated, including whether a correct UP prediction returns stake plus profit, has house edge, or has contract-specific fees.",
                "assumption_used_for_backtest": "Use an even-money payoff of plus stake on wins and minus stake on losses with zero fees.",
                "impact_if_different": "Any negative edge or fees make martingale losses compound faster and can overwhelm occasional resets.",
            },
            {
                "ambiguity": "The session rule says stop if drawdown is greater than $200 but does not define starting equity or whether the threshold is checked before or after settling a trade.",
                "assumption_used_for_backtest": "Use a starting equity of $1,000 and stop immediately after a trade causes equity drawdown to exceed $200.",
                "impact_if_different": "A different bankroll or monitoring rule changes ruin probability and whether the 50-trade cap is reached.",
            },
        ],
    }


def formalize_strategies(
    strategies: list[dict[str, Any]],
    data_sources: dict[str, str],
    output_dir: Path,
    llm_client: LLMClient,
) -> dict[str, dict[str, Any]]:
    specs: dict[str, dict[str, Any]] = {}
    llm_dir = output_dir / "llm" / "formalization"
    for strategy in strategies:
        sid = str(strategy["id"])
        prompt = formalization_prompt(strategy)
        response = llm_client.complete_json(prompt)
        write_text(llm_dir / f"{sid}_prompt.txt", prompt)
        raw_response = response.content
        if response.provider == "mock":
            spec = _mock_spec(strategy, data_sources[sid])
            raw_response = json.dumps(spec, indent=2)
        else:
            spec = json.loads(raw_response)
        write_text(llm_dir / f"{sid}_response.txt", raw_response)
        write_json(output_dir / "specs" / f"{sid}.json", spec)
        append_llm_call_log(
            output_dir=output_dir,
            stage="formalization",
            strategy_id=sid,
            provider=response.provider,
            model=response.model,
            prompt=prompt,
            input_artifacts=["strategies.json"],
            output_artifact=str(output_dir / "specs" / f"{sid}.json"),
        )
        specs[sid] = spec
    return specs

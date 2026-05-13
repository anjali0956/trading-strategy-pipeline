# Strategy Pipeline Report

This report is analysis tooling only and is not financial advice.

## A - London Breakout EUR/USD

- Instrument: EURUSD=X
- Timeframe: 15m bars used to approximate London-open logic
- Data source: synthetic_fallback_due_to_fetch_failure
- Trades: 13
- Total PnL: 0.001354
- Total return: 0.0
- Win rate: 0.461538
- Max drawdown: 0.011498
- Robustness stress PnL delta: -0.004448

### Explicit Ambiguities
- The phrase 'first hour after 8am London' does not state whether the range is 08:00-08:59 or begins after 08:00 and ends at 09:00. Assumption used: Use the 08:00-09:00 London time window and trade breakouts only after 09:00. Impact: A different range window changes both breakout levels and trade frequency, which can materially change PnL.
- The text says to close everything before New York close but does not define the exact clock time or whether broker session close is intended. Assumption used: Force flat at 21:00 Europe/London as a deterministic proxy for before New York cash close. Impact: Earlier or later forced exits change holding time and whether targets or stops are reached intraday.
- The strategy does not say how to resolve cases where both breakout levels are touched on the same bar or day. Assumption used: Take only the first threshold touched after the range completes and ignore the opposite side for that day. Impact: Allowing both sides or choosing a different intrabar priority can reverse the daily outcome.

### Critique
Strategy A critique
- Overfitting risk: the evidence base is limited to 13 trades, so any apparent edge may be unstable if market structure shifts or if the sample is not representative.
- Market regime dependence: the result likely depends on the specific volatility and intraday behavior captured in the test window, and the ledger summary shows exit behavior concentrated in {"end_of_day": 2, "stop_loss": 6, "take_profit": 5}.
- Sensitivity to assumptions: the backtest relies on documented assumptions such as Session filter: use fixed London timezone offset and skip Wednesdays., and different choices could materially alter entries, exits, and exposure.
- Execution realism: the deterministic engine ignores transaction costs, slippage, latency, spread expansion, and order rejection risk, so realized performance would likely be worse live.
- Likely failure modes: adverse trend persistence, gaps through intended exits, and changes in session behavior could increase drawdown beyond the historical maximum of 0.011498.
- Robustness judgment: this result should be treated as fragile until it survives out-of-sample testing, cost modeling, and parameter sensitivity checks.

## B - RSI mean reversion on US tech

- Instrument: QQQ
- Timeframe: 15m
- Data source: synthetic_fallback_due_to_fetch_failure
- Trades: 0
- Total PnL: 0
- Total return: 0.0
- Win rate: 0.0
- Max drawdown: 0.0
- Robustness stress PnL delta: 0

### Explicit Ambiguities
- The strategy does not say whether RSI thresholds are triggered intrabar or only on bar close. Assumption used: Evaluate RSI and entries using completed 15-minute bar closes only. Impact: Intrabar triggering would usually increase entry frequency and alter average fill prices.
- The phrase 'end of day' does not specify whether to exit on the last regular session bar, the official closing print, or any extended-hours bar. Assumption used: Exit on the final regular-hours 15-minute bar ending at 16:00 New York time. Impact: A different exit cutoff changes exposure to late-session reversals and closing gaps.
- The text says 'buy half position' without defining portfolio notional, share rounding, or whether a new trade may begin immediately after an exit on the same day. Assumption used: Use a normalized 1.0-unit position split into two 0.5-unit tranches and allow at most one completed trade cycle per day. Impact: Different sizing or same-day re-entry rules materially change turnover, slippage sensitivity, and returns.

### Critique
Strategy B critique
- Overfitting risk: the evidence base is limited to 0 trades, so any apparent edge may be unstable if market structure shifts or if the sample is not representative.
- Market regime dependence: the result likely depends on the specific volatility and intraday behavior captured in the test window, and the ledger summary shows exit behavior concentrated in {}.
- Sensitivity to assumptions: the backtest relies on documented assumptions such as Session filter: use regular-hours bars only and block new entries in the last 30 minutes., and different choices could materially alter entries, exits, and exposure.
- Execution realism: the deterministic engine ignores transaction costs, slippage, latency, spread expansion, and order rejection risk, so realized performance would likely be worse live.
- Likely failure modes: adverse trend persistence, gaps through intended exits, and changes in session behavior could increase drawdown beyond the historical maximum of 0.0.
- Robustness judgment: this result should be treated as fragile until it survives out-of-sample testing, cost modeling, and parameter sensitivity checks.

## C - Synthetic Index Martingale (volatility 75)

- Instrument: VOLATILITY_75_SYNTHETIC
- Timeframe: 1m tick-equivalent bars
- Data source: synthetic_simulation
- Trades: 50
- Total PnL: 24.0
- Total return: 0.024
- Win rate: 0.48
- Max drawdown: 63.0
- Robustness stress PnL delta: -22.0

### Explicit Ambiguities
- The description mixes tick-style contract language with a 1-minute timeframe and does not define the exact event that settles a bet. Assumption used: Treat each 1-minute close-to-close movement as one tick-equivalent binary outcome. Impact: Using true ticks instead of 1-minute steps changes both win rate distribution and the pace of drawdown.
- The payout model is not stated, including whether a correct UP prediction returns stake plus profit, has house edge, or has contract-specific fees. Assumption used: Use an even-money payoff of plus stake on wins and minus stake on losses with zero fees. Impact: Any negative edge or fees make martingale losses compound faster and can overwhelm occasional resets.
- The session rule says stop if drawdown is greater than $200 but does not define starting equity or whether the threshold is checked before or after settling a trade. Assumption used: Use a starting equity of $1,000 and stop immediately after a trade causes equity drawdown to exceed $200. Impact: A different bankroll or monitoring rule changes ruin probability and whether the 50-trade cap is reached.

### Critique
Strategy C critique
- Overfitting risk: the evidence base is limited to 50 trades, so any apparent edge may be unstable if market structure shifts or if the sample is not representative.
- Market regime dependence: the result likely depends on the specific volatility and intraday behavior captured in the test window, and the ledger summary shows exit behavior concentrated in {"win_reset": 23, "loss_double": 26, "max_trade_count_stop": 1}.
- Sensitivity to assumptions: the backtest relies on documented assumptions such as Outcome model: each 1-minute close-to-close move settles one binary UP prediction., and different choices could materially alter entries, exits, and exposure.
- Execution realism: the deterministic engine ignores transaction costs, slippage, latency, spread expansion, and order rejection risk, so realized performance would likely be worse live.
- Likely failure modes: adverse trend persistence, gaps through intended exits, and changes in session behavior could increase drawdown beyond the historical maximum of 63.0.
- Robustness judgment: this result should be treated as fragile until it survives out-of-sample testing, cost modeling, and parameter sensitivity checks.
- High risk warning: this is a martingale or loss-escalation strategy and should be treated as high risk.
- Ruin risk: a sufficiently long loss streak can force stake growth faster than capital can safely absorb, even if the stopping rule looks conservative.
- Path dependency: outcome quality depends heavily on the exact sequencing of wins and losses rather than just the average hit rate.
- Drawdown acceleration: each consecutive loss increases the next stake, so drawdown can expand non-linearly and overwhelm prior small gains.
- Why win rate may mislead: even if the win rate looks acceptable at 0.48, one clustered losing streak can erase many small wins because downside size grows with each loss.
High-risk warning: this martingale-style strategy has loss-escalation behavior and should be treated as high risk.

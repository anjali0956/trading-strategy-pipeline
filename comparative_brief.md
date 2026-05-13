# Comparative Brief

This document is analysis tooling only and is not financial advice.

## Ranking
1. A - London Breakout EUR/USD (risk-adjusted score: 1.4352)
2. B - RSI mean reversion on US tech (risk-adjusted score: -2.0)
3. C - Synthetic Index Martingale (volatility 75) (risk-adjusted score: -105.8523)

Strongest strategy: A - London Breakout EUR/USD.
Weakest strategy: C - Synthetic Index Martingale (volatility 75).

## Risk-Adjusted Reasoning
- A - London Breakout EUR/USD: total return 0.0, max drawdown 0.011498, Sharpe 4.746801, walk-forward label stable. Sensitivity read: Strategy A sensitivity interpretation: varying breakout_threshold_pips changes outcomes from -1e-06 to 1e-06, which suggests the parameter surface is moderately stable. The best deterministic result occurs at 6.25, but that should not be treated as an optimized live setting without out-of-sample confirmation.
- B - RSI mean reversion on US tech: total return 0.0, max drawdown 0.0, Sharpe 0.0, walk-forward label insufficient_data. Sensitivity read: Strategy B sensitivity interpretation: only 1 of 5 swept values generated trades, which suggests sharp tuning risk and a fragile parameter surface. The lone active region centers on 37.5, so the result looks highly dependent on threshold placement rather than broadly robust.
- C - Synthetic Index Martingale (volatility 75): total return 0.024, max drawdown 63.0, Sharpe -28.489243, walk-forward label unstable. Sensitivity read: not run

## Warnings
Robustness warning: backtests are assumption-sensitive, cost-free, and should be treated as fragile unless they survive out-of-sample and stress testing.
Retail-reader warning: small-sample backtests can look convincing while still failing in live conditions due to slippage, spreads, missed fills, and changing regimes.
Explicit high-risk warning for martingale-style strategy C: the loss-escalation design is path dependent, accelerates drawdowns, and can create ruin risk despite superficially acceptable win rates.

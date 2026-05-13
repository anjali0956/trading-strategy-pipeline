# Replayable Trading Strategy Pipeline

This project builds a staged, replayable pipeline that:

- loads natural-language strategy descriptions from `strategies.json`
- fetches or simulates deterministic OHLCV data and writes `data_manifest.json`
- formalizes each strategy into a strict JSON spec
- validates specs before backtesting
- runs deterministic backtests outside the LLM
- writes per-strategy CSV ledgers and deterministic summary metrics to `metrics.json`
- generates a separate critique step with responsible warnings

## Run

```bash
python run_pipeline.py --strategies strategies.json --output .
```

## Validate

```bash
python validate.py
```

## LLM behavior

- If `OPENAI_API_KEY` is present, the pipeline will make real Stage 1 formalization calls and critique calls through the OpenAI Chat Completions API.
- If no API key is present, it falls back to a deterministic mock provider so the pipeline remains runnable from a clean checkout.
- In both modes, prompts and raw responses are saved under `llm/`.
- Every LLM call is also logged to `llm_calls.jsonl` with stage, strategy id, provider, model, prompt hash, and input/output artifact references.

## Notes

- Numerical backtest logic and metric computation are deterministic Python code, not LLM output.
- The backtest engine consumes validated strategy specs plus OHLCV data; it does not route or calculate trades from LLM prose at execution time.
- Intrabar ordering assumption for stop and target handling is documented in `backtest_assumptions.json`: if both stop-loss and take-profit are touched in the same bar, the engine assumes the stop-loss is hit first unless the strategy spec explicitly says otherwise.
- Per-trade ledgers are written to `ledgers/{strategy_id}.csv` and include `strategy_id`, `entry_time`, `exit_time`, `direction`, `entry_price`, `exit_price`, `size`, `pnl`, `return_pct`, and `exit_reason`.
- Deterministic performance summaries are written to `metrics.json`, including annualised Sharpe ratio, Sortino ratio, exposure percentage, average trade duration, largest losing streak, and a reconciliation block that checks the summary against the ledger.
- Stage 2 critiques are written to `critiques.json`. Each critique call receives the formal JSON spec, deterministic metric summary, per-trade ledger summary statistics, a 50-point sampled equity curve, and the documented backtest assumptions.
- Walk-forward validation is written to `walk_forward.json`, using 3 chronological windows per strategy with per-window metrics and a deterministic label of `stable`, `unstable`, `degrading`, or `insufficient_data`.
- Parameter sensitivity is written to `parameter_sensitivity.json`, with deterministic sweeps for Strategy A breakout threshold and Strategy B RSI entry threshold plus a post-metrics LLM interpretation of the sweep surface.
- Adversarial scenario generation is written to `adversarial_scenarios.json`, with 3 LLM-proposed stress scenarios per strategy, deterministic path generation assumptions, backtest results, and observed failure modes.
- A one-page comparative ranking is written to `comparative_brief.md`.
- Synthetic data generation is reproducible through fixed seeds and documented parameters in `data_manifest.json`.
- Martingale-style strategies are explicitly flagged as high risk during critique.
- This repository is analysis tooling only and must not be treated as financial advice.

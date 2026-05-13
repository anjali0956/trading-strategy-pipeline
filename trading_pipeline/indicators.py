from __future__ import annotations

from typing import Sequence


def compute_rsi(closes: Sequence[float], period: int = 14) -> list[float | None]:
    if len(closes) < 2:
        return [None for _ in closes]
    gains = [0.0]
    losses = [0.0]
    for idx in range(1, len(closes)):
        delta = closes[idx] - closes[idx - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))

    rsis: list[float | None] = [None] * len(closes)
    if len(closes) <= period:
        return rsis

    avg_gain = sum(gains[1 : period + 1]) / period
    avg_loss = sum(losses[1 : period + 1]) / period

    def to_rsi(current_gain: float, current_loss: float) -> float:
        if current_loss == 0:
            return 100.0
        rs = current_gain / current_loss
        return 100.0 - (100.0 / (1.0 + rs))

    rsis[period] = to_rsi(avg_gain, avg_loss)
    for idx in range(period + 1, len(closes)):
        avg_gain = ((avg_gain * (period - 1)) + gains[idx]) / period
        avg_loss = ((avg_loss * (period - 1)) + losses[idx]) / period
        rsis[idx] = to_rsi(avg_gain, avg_loss)
    return rsis

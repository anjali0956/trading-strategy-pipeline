from __future__ import annotations

import csv
import json
import math
import random
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .io_utils import ensure_dir, write_json


@dataclass
class StrategyData:
    strategy_id: str
    source: str
    instrument: str
    timeframe: str
    csv_path: Path
    metadata: dict[str, Any]


def _dt_to_epoch(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp())


def _write_ohlcv_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    ensure_dir(path.parent)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["timestamp", "open", "high", "low", "close", "volume"])
        writer.writeheader()
        writer.writerows(rows)


def _fetch_yahoo_ohlcv(symbol: str, interval: str, lookback_days: int) -> list[dict[str, Any]]:
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=lookback_days)
    query = urllib.parse.urlencode(
        {
            "period1": _dt_to_epoch(start),
            "period2": _dt_to_epoch(end),
            "interval": interval,
            "includePrePost": "false",
            "events": "div,splits",
        }
    )
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?{query}"
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))
    result = payload["chart"]["result"][0]
    quotes = result["indicators"]["quote"][0]
    rows: list[dict[str, Any]] = []
    for idx, ts in enumerate(result["timestamp"]):
        o = quotes["open"][idx]
        h = quotes["high"][idx]
        l = quotes["low"][idx]
        c = quotes["close"][idx]
        v = quotes.get("volume", [0] * len(result["timestamp"]))[idx]
        if None in (o, h, l, c):
            continue
        rows.append(
            {
                "timestamp": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(),
                "open": float(o),
                "high": float(h),
                "low": float(l),
                "close": float(c),
                "volume": int(v or 0),
            }
        )
    return rows


def _simulate_gbm_ohlcv(
    bars: int,
    initial_price: float,
    sigma_annualized: float,
    drift: float,
    seed: int,
    timeframe_minutes: int,
) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    steps_per_year = 365 * 24 * (60 / timeframe_minutes)
    dt = 1.0 / steps_per_year
    timestamps = [datetime(2024, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=timeframe_minutes * idx) for idx in range(bars)]
    prices = [initial_price]
    for _ in range(1, bars + 1):
        shock = rng.gauss(0.0, 1.0)
        next_price = prices[-1] * math.exp((drift - 0.5 * sigma_annualized**2) * dt + sigma_annualized * math.sqrt(dt) * shock)
        prices.append(next_price)
    rows: list[dict[str, Any]] = []
    for idx in range(bars):
        o = prices[idx]
        c = prices[idx + 1]
        wiggle = abs(c - o) + (0.0005 * initial_price)
        h = max(o, c) + wiggle * 0.3
        l = min(o, c) - wiggle * 0.3
        rows.append(
            {
                "timestamp": timestamps[idx].isoformat(),
                "open": round(o, 6),
                "high": round(h, 6),
                "low": round(max(l, 0.0001), 6),
                "close": round(c, 6),
                "volume": 0,
            }
        )
    return rows


def fetch_or_simulate_data(strategies: list[dict[str, Any]], output_dir: Path) -> tuple[dict[str, StrategyData], dict[str, Any]]:
    data_dir = ensure_dir(output_dir / "data")
    manifest: dict[str, Any] = {"generated_at": datetime.now(timezone.utc).isoformat(), "datasets": []}
    results: dict[str, StrategyData] = {}

    for strategy in strategies:
        sid = str(strategy["id"])
        if "EURUSD" in strategy["description"].upper():
            symbol = "EURUSD=X"
            timeframe = "15m"
            preferred_source = "yahoo_finance_chart_api"
            lookback_days = 60
            csv_path = data_dir / f"{sid}.csv"
            metadata: dict[str, Any]
            try:
                rows = _fetch_yahoo_ohlcv(symbol, timeframe, lookback_days)
                metadata = {
                    "strategy_id": sid,
                    "instrument": symbol,
                    "timeframe": timeframe,
                    "source": preferred_source,
                    "rows": len(rows),
                    "fallback_used": False,
                }
                source = preferred_source
            except Exception as exc:
                rows = _simulate_gbm_ohlcv(60 * 24, 1.08, 0.12, 0.0, 101, 15)
                metadata = {
                    "strategy_id": sid,
                    "instrument": symbol,
                    "timeframe": timeframe,
                    "source": "synthetic_fallback_due_to_fetch_failure",
                    "rows": len(rows),
                    "fallback_used": True,
                    "fetch_error": f"{type(exc).__name__}: {exc}",
                    "simulation": {
                        "process": "geometric_brownian_motion",
                        "drift": 0.0,
                        "sigma": 0.12,
                        "seed": 101,
                        "timeframe": "15 minute",
                        "initial_price": 1.08,
                    },
                }
                source = metadata["source"]
        elif "QQQ" in strategy["description"].upper():
            symbol = "QQQ"
            timeframe = "15m"
            preferred_source = "yahoo_finance_chart_api"
            lookback_days = 60
            csv_path = data_dir / f"{sid}.csv"
            try:
                rows = _fetch_yahoo_ohlcv(symbol, timeframe, lookback_days)
                metadata = {
                    "strategy_id": sid,
                    "instrument": symbol,
                    "timeframe": timeframe,
                    "source": preferred_source,
                    "rows": len(rows),
                    "fallback_used": False,
                }
                source = preferred_source
            except Exception as exc:
                rows = _simulate_gbm_ohlcv(60 * 24, 400.0, 0.22, 0.0, 202, 15)
                metadata = {
                    "strategy_id": sid,
                    "instrument": symbol,
                    "timeframe": timeframe,
                    "source": "synthetic_fallback_due_to_fetch_failure",
                    "rows": len(rows),
                    "fallback_used": True,
                    "fetch_error": f"{type(exc).__name__}: {exc}",
                    "simulation": {
                        "process": "geometric_brownian_motion",
                        "drift": 0.0,
                        "sigma": 0.22,
                        "seed": 202,
                        "timeframe": "15 minute",
                        "initial_price": 400.0,
                    },
                }
                source = metadata["source"]
        else:
            symbol = "VOLATILITY_75_SYNTHETIC"
            timeframe = "1m"
            csv_path = data_dir / f"{sid}.csv"
            rows = _simulate_gbm_ohlcv(1500, 100.0, 0.75, 0.0, 123, 1)
            metadata = {
                "strategy_id": sid,
                "instrument": symbol,
                "timeframe": timeframe,
                "source": "synthetic_simulation",
                "rows": len(rows),
                "fallback_used": False,
                "simulation": {
                    "process": "geometric_brownian_motion",
                    "drift": 0,
                    "sigma": "0.75 / sqrt(year)",
                    "seed": 123,
                    "timeframe": "1 minute",
                    "initial_price": 100,
                },
            }
            source = metadata["source"]

        _write_ohlcv_csv(csv_path, rows)
        results[sid] = StrategyData(
            strategy_id=sid,
            source=source,
            instrument=symbol,
            timeframe=timeframe,
            csv_path=csv_path,
            metadata=metadata,
        )
        manifest["datasets"].append({**metadata, "path": str(csv_path)})

    write_json(output_dir / "data_manifest.json", manifest)
    return results, manifest


def load_ohlcv(csv_path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            rows.append(
                {
                    "timestamp": row["timestamp"],
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "volume": float(row["volume"]),
                }
            )
    return rows

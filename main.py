"""Meridian Week Drift Equities - sandbox entrypoint (offline, deterministic).

Copies PREDICTED.json to the output directory and prints the strategy card.
Live trading runs outside the sandbox via live.py against predicted.gg.

Strategy (regime-fit, chosen 2026-12-23 after market analysis, see README):
US equities ripped into Christmas week (SPY +4.9% in five sessions, QQQ
+7.3%, VIX collapsed 25 -> 17.3), price above the 20-day mean but still
below the 50-day mean: a sharp relief rally inside a larger downtrend,
with thin holiday liquidity and an early close on Dec 24. Scoring is
MPPM(gamma=10) over five NYSE sessions, which heavily penalises variance,
so chasing momentum at size after a +5% week is the wrong family, and
shorting into the Santa-drift window fights the seasonal bid. The bot
keeps total exposure under ~8% of the $100k paper equity, buys $1k
tranches of SPY/QQQ/MSFT/AAPL only on intraday dips below the session
EMA in an uptrend day, takes profit at +0.7%, stops at -1.0%, and
flattens 20 minutes before every close (no overnight gap risk).
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

STRATEGY_CARD = {
    "name": "Meridian Week Drift Equities",
    "venue": "predicted.gg paper trading",
    "assets": ["SPY", "QQQ", "MSFT", "AAPL"],
    "sessions_utc": ["2026-12-23", "2026-12-24 (early close)", "2026-12-28",
                     "2026-12-29", "2026-12-30"],
    "max_total_exposure_usd": 8000,
    "tranche_usd": 1000,
    "entry": "intraday dip below session EMA20(5m), uptrend day filter",
    "take_profit_pct": 0.7,
    "stop_loss_pct": -1.0,
    "flatten_before_close_min": 20,
    "objective": "MPPM(gamma=10): steady small gains, minimal variance",
}


def main() -> int:
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", Path(__file__).resolve().parent))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    output_dir.mkdir(parents=True, exist_ok=True)
    src = bot_dir / "PREDICTED.json"
    dst = output_dir / "PREDICTED.json"
    try:
        shutil.copyfile(src, dst)
    except OSError as exc:
        print(f"PREDICTED.json could not be copied from {bot_dir}: {exc}", file=sys.stderr)
        return 1
    for key in sorted(STRATEGY_CARD):
        print(f"{key}: {STRATEGY_CARD[key]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

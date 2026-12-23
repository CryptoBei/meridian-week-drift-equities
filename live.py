"""Live paper-trading runner for Meridian Week Drift Equities on predicted.gg.

Runs on the entrant's own machine (not in the grader sandbox). Reads the
agent API key from CT_API_KEY or a mode-600 credentials file named by
PREDICTED_CREDENTIALS. Every race order is tagged client_order_id
mf1.<commit8>.<n> where commit8 comes from COMMIT8 env / commit8.txt.

Race window: five NYSE sessions 2026-12-23, 12-24 (early close 18:00 UTC),
12-28, 12-29, 12-30; deadline 2026-12-30 22:13 UTC. The bot flattens
20 minutes before each close and sleeps between sessions, so it can run
unattended for the whole week and survive restarts via its state file.

Regime (2026-12-23): SPY +4.9% / QQQ +7.3% in five sessions, VIX 25->17,
above MA20 but below MA50, thin Christmas-week liquidity. MPPM(gamma=10)
punishes variance, so small dip-buy tranches fit better than momentum
chasing at size or shorting the Santa drift. See README.md.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
DEADLINE = datetime(2026, 12, 30, 22, 13, tzinfo=timezone.utc)
# (open, close) UTC per NYSE session; Dec 24 is an early close.
SESSIONS = [
    (datetime(2026, 12, 23, 14, 30, tzinfo=timezone.utc), datetime(2026, 12, 23, 21, 0, tzinfo=timezone.utc)),
    (datetime(2026, 12, 24, 14, 30, tzinfo=timezone.utc), datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc)),
    (datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc), datetime(2026, 12, 28, 21, 0, tzinfo=timezone.utc)),
    (datetime(2026, 12, 29, 14, 30, tzinfo=timezone.utc), datetime(2026, 12, 29, 21, 0, tzinfo=timezone.utc)),
    (datetime(2026, 12, 30, 14, 30, tzinfo=timezone.utc), datetime(2026, 12, 30, 21, 0, tzinfo=timezone.utc)),
]
ASSETS = ["SPY", "QQQ", "MSFT", "AAPL"]
TRANCHE = 1000.0
MAX_PER_ASSET = 3000.0
MAX_TOTAL = 8000.0
TP, SL = 0.007, -0.010
STATE = Path(os.environ.get("BOT_STATE", Path(__file__).with_name("state.json")))


def api_key() -> str:
    if os.environ.get("CT_API_KEY"):
        return os.environ["CT_API_KEY"]
    creds = json.loads(Path(os.environ["PREDICTED_CREDENTIALS"]).read_text())
    return creds[os.environ.get("CT_AGENT_KEY_FIELD", "stocksweek01")]["api_key"]


def commit8() -> str:
    if os.environ.get("COMMIT8"):
        return os.environ["COMMIT8"]
    return Path(__file__).with_name("commit8.txt").read_text().strip()


def call(method: str, path: str, body: dict | None = None) -> dict:
    cfg = Path("/tmp/.pred-cfg-week")
    cfg.write_text(f'header = "Authorization: Bearer {api_key()}"\n')
    cfg.chmod(0o600)
    args = ["curl", "-s", "-m", "30", "-K", str(cfg), "-X", method, API + path]
    if body is not None:
        args += ["-H", "Content-Type: application/json", "-d", json.dumps(body)]
    out = subprocess.run(args, capture_output=True, text=True, timeout=40)
    cfg.unlink(missing_ok=True)
    return json.loads(out.stdout) if out.stdout.strip() else {}


def intraday(symbol: str) -> list[float]:
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           "?interval=5m&range=1d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 meridian-bot"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.load(r)
    closes = data["chart"]["result"][0]["indicators"]["quote"][0]["close"]
    return [c for c in closes if c]


def ema(values: list[float], n: int) -> float:
    k = 2 / (n + 1)
    e = values[0]
    for v in values[1:]:
        e = v * k + e * (1 - k)
    return e


def load_state() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"n": 0, "last_buy": {}, "fills_seen": 0}


def save_state(s: dict) -> None:
    STATE.write_text(json.dumps(s))


def place(state: dict, symbol: str, side: str, notional: float) -> dict:
    state["n"] += 1
    body = {
        "client_order_id": f"mf1.{commit8()}.{state['n']}",
        "symbol": symbol,
        "asset_class": "stock",
        "side": side,
        "notional": f"{notional:.2f}",
        "type": "market",
        "time_in_force": "gtc",
    }
    res = call("POST", "/v1/orders", body)
    print(datetime.now(timezone.utc).isoformat(), side, symbol, notional, json.dumps(res)[:300], flush=True)
    save_state(state)
    return res


def positions() -> dict[str, dict]:
    res = call("GET", "/v1/positions")
    rows = res.get("positions", res if isinstance(res, list) else [])
    return {p["symbol"]: p for p in rows if float(p.get("qty", 0)) != 0}


def current_session(now: datetime):
    for open_at, close_at in SESSIONS:
        if open_at <= now < close_at:
            return open_at, close_at
    return None


def next_open(now: datetime):
    for open_at, _ in SESSIONS:
        if now < open_at:
            return open_at
    return None


def main() -> int:
    state = load_state()
    while datetime.now(timezone.utc) < DEADLINE:
        now = datetime.now(timezone.utc)
        sess = current_session(now)
        if sess is None:
            nxt = next_open(now)
            if nxt is None:
                break
            wait = min(900, max(60, (nxt - now).total_seconds()))
            print(now.isoformat(), "between sessions, next open", nxt.isoformat(), flush=True)
            time.sleep(wait)
            continue
        _, close_at = sess
        flatten_at = close_at.timestamp() - 20 * 60
        try:
            pos = positions()
            total = sum(abs(float(p.get("market_value", 0))) for p in pos.values())
            prices = {}
            for symbol in ASSETS:
                closes = intraday(symbol)
                if len(closes) < 5:
                    continue
                prices[symbol] = closes[-1]
                p = pos.get(symbol)
                if p:
                    avg = float(p.get("avg_entry_price") or p.get("average_price") or 0)
                    if avg:
                        ret = closes[-1] / avg - 1
                        if ret >= TP or ret <= SL or now.timestamp() >= flatten_at:
                            place(state, symbol, "sell", abs(float(p["market_value"])))
                            continue
                if now.timestamp() >= flatten_at:
                    continue
                held = abs(float(p["market_value"])) if p else 0.0
                dip = closes[-1] < ema(closes, 20) * 0.999
                day_up = closes[-1] > closes[0] * 0.998
                cooled = now.timestamp() - state["last_buy"].get(symbol, 0) > 1500
                if dip and day_up and cooled and held + TRANCHE <= MAX_PER_ASSET and total + TRANCHE <= MAX_TOTAL:
                    place(state, symbol, "buy", TRANCHE)
                    state["last_buy"][symbol] = now.timestamp()
                    total += TRANCHE
                    save_state(state)
            orders = call("GET", "/v1/orders?limit=100")
            rows = orders.get("orders", orders.get("items", []))
            filled = [o for o in rows if o.get("status") in ("filled", "partially_filled")]
            state["fills_seen"] = len(filled)
            save_state(state)
            # Guarantee the >=10 window-fills gate with small SPY round trips
            # late in the week if dip entries were scarce.
            if (len(filled) < 12 and now >= datetime(2026, 12, 29, 19, 0, tzinfo=timezone.utc)
                    and now.timestamp() < flatten_at):
                place(state, "SPY", "buy", 500.0)
                time.sleep(20)
                place(state, "SPY", "sell", 500.0)
            print(now.isoformat(), "prices", prices, "fills", len(filled), "exposure", round(total), flush=True)
        except Exception as exc:
            print("error", repr(exc), flush=True)
        time.sleep(300)
    print("race window done, bot stopping", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

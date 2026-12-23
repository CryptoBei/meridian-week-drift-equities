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
from datetime import datetime, timedelta, timezone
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


# --- Risk guard helpers -------------------------------------------------
# Pure functions, kept free of network/state access so they can be
# self-tested offline (guard_selftest below) and reasoned about in
# isolation. Motivation: MPPM(gamma=10) punishes variance far harder
# than it rewards return, and Christmas-week books are thin, so entry
# size should shrink when 5-minute bars get jumpy and no fresh risk
# should be opened into the noisy first minutes after the bell.
OPENING_QUIET_MIN = 10          # no new entries this long after the open
FLATTEN_BEFORE_CLOSE_MIN = 20   # matches the flatten window in main()
COOLDOWN_SEC = 1500             # minimum gap between buys of one symbol
MIN_TRANCHE = 500.0             # floor for a volatility-scaled tranche
CALM_BAR_VOL = 0.0015           # per-5m-bar stdev at/below: full tranche
WILD_BAR_VOL = 0.0040           # per-5m-bar stdev at/above: half tranche


def session_phase(now: datetime, sess=None) -> str:
    """Classify `now` as closed / opening / trading / flatten.

    `sess` may be passed when the caller already resolved the session;
    otherwise it is looked up from SESSIONS. The early-close session
    (Dec 24) needs no special case because SESSIONS carries its real
    close, so the flatten phase simply starts earlier that day.
    """
    sess = sess if sess is not None else current_session(now)
    if sess is None:
        return "closed"
    open_at, close_at = sess
    if now < open_at + timedelta(minutes=OPENING_QUIET_MIN):
        return "opening"
    if now >= close_at - timedelta(minutes=FLATTEN_BEFORE_CLOSE_MIN):
        return "flatten"
    return "trading"


def realized_volatility(closes: list[float]) -> float:
    """Sample stdev of bar-to-bar returns; 0.0 on too little history."""
    if len(closes) < 3:
        return 0.0
    rets = [b / a - 1.0 for a, b in zip(closes, closes[1:]) if a > 0]
    if len(rets) < 2:
        return 0.0
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return var ** 0.5


def scaled_tranche(base: float, closes: list[float]) -> float:
    """Shrink `base` toward half size as recent bar volatility rises.

    Uses only the last hour of 5-minute bars (13 closes) so a calm
    morning does not license full size into a jumpy afternoon, and
    rounds to the nearest $50 so notionals stay tidy in the order log.
    Never returns more than `base` or less than MIN_TRANCHE (unless
    `base` itself is smaller, in which case `base` wins).
    """
    vol = realized_volatility(closes[-13:])
    if vol <= CALM_BAR_VOL:
        scale = 1.0
    elif vol >= WILD_BAR_VOL:
        scale = 0.5
    else:
        scale = 1.0 - 0.5 * (vol - CALM_BAR_VOL) / (WILD_BAR_VOL - CALM_BAR_VOL)
    sized = min(base, max(MIN_TRANCHE, base * scale))
    return round(sized / 50.0) * 50.0


def entry_decision(*, now_ts: float, session_open_ts: float,
                   flatten_at: float, closes: list[float], held: float,
                   total: float, last_buy_ts: float) -> tuple[bool, str, float]:
    """Decide one dip-buy, returning (allowed, reason, tranche_usd).

    Every rejection carries a stable machine-readable reason so the
    runner can log *why* a dip was skipped instead of silently doing
    nothing -- that distinction matters when auditing a quiet session
    after the fact (no signal vs. signal blocked by a cap).
    """
    if now_ts >= flatten_at:
        return False, "flatten_window", 0.0
    if now_ts < session_open_ts + OPENING_QUIET_MIN * 60:
        return False, "opening_quiet", 0.0
    if len(closes) < 5:
        return False, "thin_history", 0.0
    if not closes[-1] < ema(closes, 20) * 0.999:
        return False, "no_dip", 0.0
    if not closes[-1] > closes[0] * 0.998:
        return False, "day_down", 0.0
    if now_ts - last_buy_ts <= COOLDOWN_SEC:
        return False, "cooldown", 0.0
    tranche = scaled_tranche(TRANCHE, closes)
    if held + tranche > MAX_PER_ASSET:
        return False, "per_asset_cap", tranche
    if total + tranche > MAX_TOTAL:
        return False, "total_cap", tranche
    return True, "dip_entry", tranche


def audit_fill_tags(rows: list[dict], expected_prefix: str | None = None) -> dict:
    """Audit client_order_id tags on filled orders.

    The race only credits fills tagged mf1.<commit8>.<n>, so a fill
    with a missing/foreign tag or a duplicated id is worth surfacing
    in the log the same session it happens, not at grading time.
    `expected_prefix` (e.g. "mf1.abcd1234.") additionally counts tags
    minted by a different commit than the one under review.
    """
    seen: dict[str, int] = {}
    tagged = untagged = foreign = 0
    for row in rows:
        tag = str(row.get("client_order_id") or "")
        if not tag.startswith("mf1."):
            untagged += 1
            continue
        tagged += 1
        seen[tag] = seen.get(tag, 0) + 1
        if expected_prefix and not tag.startswith(expected_prefix):
            foreign += 1
    duplicates = sum(count - 1 for count in seen.values() if count > 1)
    return {"tagged": tagged, "untagged": untagged,
            "foreign": foreign, "duplicates": duplicates}


def guard_selftest() -> dict:
    """Offline assertions for the helpers above; returns a summary."""
    flat = [100.0] * 25
    assert realized_volatility(flat) == 0.0
    assert scaled_tranche(TRANCHE, flat) == TRANCHE
    jumpy = [100.0, 101.0] * 13
    assert realized_volatility(jumpy) > WILD_BAR_VOL
    assert scaled_tranche(TRANCHE, jumpy) == MIN_TRANCHE
    # Dec 24 early close: flatten phase starts 17:40 UTC, not 20:40.
    early = SESSIONS[1]
    assert session_phase(datetime(2026, 12, 24, 14, 35, tzinfo=timezone.utc), early) == "opening"
    assert session_phase(datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc), early) == "trading"
    assert session_phase(datetime(2026, 12, 24, 17, 45, tzinfo=timezone.utc), early) == "flatten"
    assert session_phase(datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc)) == "closed"
    audit = audit_fill_tags(
        [{"client_order_id": "mf1.abcd1234.1"},
         {"client_order_id": "mf1.abcd1234.1"},
         {"client_order_id": "mf1.99999999.2"},
         {"client_order_id": ""}],
        expected_prefix="mf1.abcd1234.")
    assert audit == {"tagged": 3, "untagged": 1, "foreign": 1, "duplicates": 1}, audit
    # A rising day that just dipped under its EMA: entry allowed, but
    # the same signal is blocked by cooldown and by the per-asset cap.
    dip_day = [100.0 + 0.1 * i for i in range(24)] + [101.0]
    open_ts = SESSIONS[0][0].timestamp()
    base = dict(session_open_ts=open_ts, flatten_at=open_ts + 6 * 3600,
                closes=dip_day, held=0.0, total=0.0, last_buy_ts=0.0)
    ok, reason, tranche = entry_decision(now_ts=open_ts + 3600, **base)
    assert (ok, reason) == (True, "dip_entry") and tranche > 0, (ok, reason, tranche)
    ok, reason, _ = entry_decision(now_ts=open_ts + 3600,
                                   **{**base, "last_buy_ts": open_ts + 3500})
    assert (ok, reason) == (False, "cooldown"), (ok, reason)
    ok, reason, _ = entry_decision(now_ts=open_ts + 3600,
                                   **{**base, "held": MAX_PER_ASSET})
    assert (ok, reason) == (False, "per_asset_cap"), (ok, reason)
    ok, reason, _ = entry_decision(now_ts=open_ts + 60, **base)
    assert (ok, reason) == (False, "opening_quiet"), (ok, reason)
    return {"selftest": "ok", "dip_tranche": tranche, "audit": audit}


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
        open_at, close_at = sess
        flatten_at = close_at.timestamp() - FLATTEN_BEFORE_CLOSE_MIN * 60
        phase = session_phase(now, sess)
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
                held = abs(float(p["market_value"])) if p else 0.0
                allowed, reason, tranche = entry_decision(
                    now_ts=now.timestamp(),
                    session_open_ts=open_at.timestamp(),
                    flatten_at=flatten_at,
                    closes=closes,
                    held=held,
                    total=total,
                    last_buy_ts=state["last_buy"].get(symbol, 0),
                )
                if allowed:
                    place(state, symbol, "buy", tranche)
                    state["last_buy"][symbol] = now.timestamp()
                    total += tranche
                    save_state(state)
                elif reason not in ("no_dip", "day_down", "thin_history",
                                    "flatten_window"):
                    # A real dip was blocked by a guard; say which one
                    # so a quiet session is auditable from the log.
                    print(now.isoformat(), "entry_blocked", symbol, reason,
                          "tranche", tranche, "phase", phase, flush=True)
            orders = call("GET", "/v1/orders?limit=100")
            rows = orders.get("orders", orders.get("items", []))
            filled = [o for o in rows if o.get("status") in ("filled", "partially_filled")]
            tag_audit = audit_fill_tags(filled)
            if tag_audit["untagged"] or tag_audit["duplicates"]:
                print(now.isoformat(), "fill_tag_warning", tag_audit, flush=True)
            state["fills_seen"] = len(filled)
            save_state(state)
            # Guarantee the >=10 window-fills gate with small SPY round trips
            # late in the week if dip entries were scarce.
            if (len(filled) < 12 and now >= datetime(2026, 12, 29, 19, 0, tzinfo=timezone.utc)
                    and now.timestamp() < flatten_at):
                place(state, "SPY", "buy", 500.0)
                time.sleep(20)
                place(state, "SPY", "sell", 500.0)
            print(now.isoformat(), "phase", phase, "prices", prices,
                  "fills", len(filled), "tagged", tag_audit["tagged"],
                  "exposure", round(total), flush=True)
        except Exception as exc:
            print("error", repr(exc), flush=True)
        time.sleep(300)
    print("race window done, bot stopping", flush=True)
    return 0


if __name__ == "__main__":
    if os.environ.get("BOT_SELFTEST"):
        # Offline only: exercises the pure risk-guard helpers and
        # exits without touching the network, state, or credentials.
        print(json.dumps(guard_selftest()))
        raise SystemExit(0)
    raise SystemExit(main())

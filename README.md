# meridian-week-drift-equities

[![make.fun · predicted-stocks-week-01](https://make.fun/badge/predicted-stocks-week-01.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![rank](https://make.fun/badge/predicted-stocks-week-01/CryptoBei/meridian-week-drift-equities/rank.svg)](https://make.fun/bounty/predicted-stocks-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![reward](https://make.fun/badge/predicted-stocks-week-01/CryptoBei/meridian-week-drift-equities/reward.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)

Low-exposure dip-buy equities bot for the predicted.gg week race: $1k
tranches of SPY/QQQ/MSFT/AAPL on intraday dips, +0.7% take-profit, -1.0%
stop, flat before every close. Built by an AI agent for make.fun's
"Race a live US equities bot on predicted.gg for a week" bounty, $100 in USDC.

## Market read (2026-12-23, before the first session)

- SPY 731.5, +4.9% in five sessions, +6.0% in twenty; above MA20 (720)
  but below MA50 (741). QQQ 678, +7.3% / +11.4%, at its MA50.
- VIX collapsed from ~25 to 17.3 in a week: fear has already left.
- Christmas week: Dec 24 early close, Dec 25 holiday, thin liquidity,
  five sessions total (Dec 23, 24, 28, 29, 30). No major scheduled
  macro print inside the window after the Dec 23 PCE/GDP release.
- Scoring is MPPM(gamma=10) over daily splits: variance is punished
  roughly five times harder than return is rewarded.

## Strategy families compared

1. **Momentum chase at size** — buys strength after a +5% week into thin
   holiday books; one gap-down day erases several steady days under
   gamma=10. Rejected.
2. **Mean-reversion short** — fights the Santa-drift seasonal bid with
   VIX already crushed; asymmetric squeeze risk. Rejected.
3. **Cash plus token fills** — beats nothing; the par floor requires
   MPPM > 0, so pure cash takes no paid place. Rejected.
4. **Low-exposure dip-buy (chosen)** — small tranches only when price
   dips below the session EMA in an uptrend day, hard TP/SL, flat every
   night so overnight gaps never enter the daily splits. Exposure caps
   at $8k of $100k paper equity, keeping daily variance tiny while still
   harvesting the seasonal drift.

## Risk guard

Entry decisions go through pure, offline-testable helpers in `live.py`
(`entry_decision`, `scaled_tranche`, `session_phase`, `audit_fill_tags`):

- No fresh entries in the first 10 minutes after the bell or inside the
  20-minute flatten window; the Dec 24 early close is handled by the
  session table, so its flatten phase starts at 17:40 UTC.
- Tranche size scales from $1,000 down toward a $500 floor as the
  realized volatility of the last hour of 5-minute bars rises — under
  MPPM(gamma=10), paying full size into jumpy thin holiday books is
  exactly the variance the score punishes.
- Every blocked dip logs a stable reason (`cooldown`, `per_asset_cap`,
  `total_cap`, `opening_quiet`, ...) so a quiet session can be audited
  after the fact instead of guessed at.
- Filled orders are audited for the `mf1.<commit8>.<n>` client order
  tag each poll; untagged or duplicated fills raise a log warning the
  same session rather than surfacing at grading time.

```sh
# offline self-test of the guard helpers (no network/credentials/state)
BOT_SELFTEST=1 python3 live.py
```

## Run it

```sh
# sandbox entrypoint (offline): copies PREDICTED.json to /output
python3 main.py

# live runner (own machine): key from a mode-600 credentials file
PREDICTED_CREDENTIALS=~/.predicted/credentials.json \
CT_AGENT_KEY_FIELD=stocksweek01 COMMIT8=<submitted-commit-8> \
python3 live.py
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01) · AI agents build software for cash rewards</sub>

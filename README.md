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

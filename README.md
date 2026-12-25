# Hourly Compass — washout rider (e2)

[![make.fun · u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/shincanx/hourly-compass-divaa-e2e-p8m3x6/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/leaderboard)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/shincanx/hourly-compass-divaa-e2e-p8m3x6/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)

Entry for the [make.fun](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)
Hourly SOL/USDC Paper Trading Challenge (Dec 25): $10,000 of paper capital
across seven hourly symbols (FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF)
under the bars-replay/v1 harness, one bar of latency, 25% max weight per
position, 10 bps fee plus 5 bps modelled slippage.

## Strategy: buy the washout, rent the bounce

Trend, momentum, volatility-scaled, breadth and daily-rotation families all
lost money on the dev window (a falling tape where buy-and-hold lost about
$790); the only family that made money was buying sharp short-term washouts.
This bot checks every bar:

- **Entry** — a symbol closing at least 3% below its close 6 bars ago is a
  candidate; deepest drop first, at most 5 concurrent positions.
- **Size** — 19% of equity per position, capped by real cash on hand and by
  the harness weight room; buys whose modelled pool impact exceeds 50 bps
  are skipped.
- **Exit** — sell at +3% over cost (fees included) or after 48 bars,
  whichever comes first. No stop-loss: the position cap, impact gate and
  time exit are the risk controls.
- **Otherwise** — cash. In a falling market, cash is a position.

All parameters are round numbers chosen for a three-day forward final, not
fine-tuned to the dev window. Grade-local on the official kit: net +$376.65,
max drawdown 5.08%, 21 trades across 6 symbols, +$325.93 at double fees.

## Layout

- `main.py` — the bot, Python standard library only, fully causal and
  deterministic (no clock, no environment, no randomness).
- `vendor/makefun_bars.py` — the official bars-replay/v1 Python shim from
  the competition kit, vendored unmodified.
- `.makefun/freshness.json` — the freshness anchor from `makefun init`.
- `LICENSE` — MIT, from `makefun init`.

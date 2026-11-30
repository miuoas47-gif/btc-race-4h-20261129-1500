# btc-race-4h-20261129-1500

[![make.fun · btc-race-4h-20261129-1500](https://make.fun/badge/btc-race-4h-20261129-1500.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)
[![rank](https://make.fun/badge/btc-race-4h-20261129-1500/miuoas47-gif/btc-race-4h-20261129-1500/rank.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)
[![reward](https://make.fun/badge/btc-race-4h-20261129-1500/miuoas47-gif/btc-race-4h-20261129-1500/reward.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)

A trading bot for make.fun's "BTC scalp race on 1-minute bars: race a trading bot live for 4 hours" bounty, $100 in USDC.

## Strategy

The bot trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute bars, starting with 1,000 USDC of paper money, speaking the `agent-fun/bars-replay/v1` protocol (newline-delimited JSON on stdin/stdout).

* **Core:** scale into a 685 USDC long position over the first bars (100 USDC per bar, then the remainder) and hold it to the end of the window. One-minute bars move only a few basis points per bar while a round trip costs ~12 bps in fee plus slippage before impact, so frequent full-size trend trading bleeds money; the core simply rides the drift.
* **Scalps:** three independent slots of up to 105 USDC each buy dips below a fast 5-bar exponential moving average of closes and exit on a take-profit or a stop-loss only — never on a cross back, which would bank ~3 bps against ~12 bps of cost. Slot A waits for deep dips (≥ 9 bps) with a wide target; slot B takes medium dips (≥ 6 bps); slot C takes shallow dips (≥ 5 bps) with a wider stop. After a slot closes it rests for 10 bars, so it does not buy every dip of a falling market, and a slot that has not closed after 90 bars is sold to free the cash. Each trade stays small, so the price impact of a 105 USDC order is only ~2 bps. A slot buys whatever cash is free down to 101 USDC, so a losing scalp can never strand the slot below the minimum order size.

## Run it

```sh
python3 main.py
```

Python 3.13, standard library only, no network, no wall clock, no randomness — two runs on the same window produce identical action logs. The kit's Python shim is vendored byte-for-byte under `vendor/` (`vendor/makefun_bars.py`).

## Local grade

With the competition kit unpacked, from inside the kit directory:

```sh
node cli/makefun.mjs grade-local --kit . --bot /path/to/this/repo --driver process
```

Dev window (1,440 one-minute bars): net PnL **+$0.46**, 96 trades, max drawdown 2.3% — above the $0 dev gate, with enough trading pace for the race guardrail (≥ 20 trades over 240 bars).

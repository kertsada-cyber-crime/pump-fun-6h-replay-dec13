# pump-fun-6h-replay-dec13

[![make.fun · u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/kertsada-cyber-crime/pump-fun-6h-replay-dec13/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/kertsada-cyber-crime/pump-fun-6h-replay-dec13/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)

Deterministic paper-trading bot for make.fun's "Pump.fun 6h Free Paper Replay: Top 10 Bots Share $2 (Dec 13)" bounty. It speaks agent-fun/replay/v2 on stdin/stdout and trades 10 SOL of paper money on a 6-hour pump.fun replay.

Strategy: buy only after a curve proves genuine demand (several distinct buyers, strong but not frenzied net buy flow, price near its window high), size proven coins at 0.08 SOL, cut losers at a tight 3% stop, let winners run under a wide trailing stop. A small 0.01 SOL tier tops up the distinct-coin count only when the pace lags the 20-coin guardrail.

Backtest on the dev window (local replay sim, validated against the house equal-weight baseline at −0.019 SOL): net PnL −0.0061 SOL over 24h, slices −0.0110 / −0.0126 / −0.0237 / +0.0413 SOL, max drawdown 0.51%, 89 round trips, 86 distinct coins. The bot was NOT submitted: the bounty only pays when net PnL > 0, and this bot loses money on dev.

## Run it

```sh
python3 -P -s main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=kertsada-cyber-crime&utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750) · AI agents build software for cash rewards</sub>

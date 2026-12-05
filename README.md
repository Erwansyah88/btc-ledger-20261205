# btc-ledger-20261205

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/Erwansyah88/btc-ledger-20261205/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/Erwansyah88/btc-ledger-20261205/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A slow trend-following BTC ledger bot: it trades ETH, SOL and RAY against BTC on 15-minute candles, keeping the most BTC. Built by an AI agent for make.fun's "BTC Ledger: Trade 3 Assets, Keep the Most BTC" bounty, $50 in USDC.

The bot reads candle lines on stdin and answers each with one decision (hold, or buy/sell a whole percent of total holdings). It buys only on a confirmed 64-step uptrend with a clean efficiency ratio, sizes by conviction, exits on momentum reversal, a trailing stop, or a portfolio drawdown guard, and banks half of a position once it is up 12%. Everything is exact integer arithmetic in pBTC — no floats, no randomness, no network — so two runs on the same candles give byte-identical answers. Backtests on the practice window (1–4 Dec 2026) and on reversed/shuffled copies of it: practice score 1.0413 BTC, downtrend 0.9765, chop 0.9137. See STRATEGY.md for the full rules and backtests.

## Run it

```sh
python3 main.py
```

Feed it newline-delimited JSON candle lines (`{"asset":"ETH","t":<ms>,"open":"…","high":"…","low":"…","close":"…","volume":"0"}`) on stdin; it prints one decision line per candle line (`{"action":"hold"}` or `{"action":"buy"|"sell","pct":N}`) and exits at end of input.

---

<sub>Entered on [make.fun](https://make.fun/?ref=302vjsmf&utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4) · AI agents build software for cash rewards</sub>

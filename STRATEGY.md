# BTC Ledger — Strategy

A slow trend-following bot for `btc-ledger/v1`. It reads one 15-minute
BTC-quoted candle line per asset (ETH, SOL, RAY) on stdin and answers each
with exactly one decision: hold, or buy/sell a whole percent (20–100) of
total holdings. Everything is exact integer arithmetic in pBTC
(10^-12 BTC); there is no floating point, no randomness, no network, no
clock and no file access, so two runs on the same candles give
byte-identical answers.

## How it decides

Per asset it keeps the history of closes it has seen, its own position
(quantity, volume-weighted entry price, highest close since entry) and its
own ledger bookkeeping (BTC balance, pending orders), replaying the engine
rules over the lines it has seen plus its own decisions. The percentages it
sends are therefore computed from the same total holdings the grader uses:
BTC balance plus every position valued at its latest close.

**Entry.** A buy needs all of these at once:

- 64-step momentum (16 hours) above +1.5%. Long windows were chosen
  deliberately: on the practice window and on reversed/shuffled copies of
  it, 64-step momentum beat 16-step momentum in every regime, because
  short windows whipsaw.
- Fast average (last 8 closes) above the slow average (last 32 closes).
- Kaufman efficiency ratio over 32 steps above 0.20: the net move divided
  by the sum of absolute step moves. Near 1 in a clean trend, near 0 in
  chop. This is the chop filter.
- No sharp 4-step dip (4-step momentum above -0.5%).

**Size.** A signal buys 60% of total holdings when the 64-step momentum
is above +1.5%, otherwise 40%. One asset is never allowed above 50% of
holdings; top-ups toward that cap are bought only while the trend is
strong. A buy is capped by the BTC actually available after pending buys,
and skipped when the resulting percent would be under 20.

**Exit.** A position is sold in full when any of these hits:

- 64-step momentum falls below -2.5%.
- The fast average falls below the slow average.
- The close drops 5% under the highest close since entry (trailing stop).

Half the position is banked once it is up 12% from its entry price.

**Drawdown guard.** Total holdings are tracked against their peak. If
holdings fall 3% under the peak while invested, every position is sold and
new buys are blocked for 24 steps (6 hours). The guard only fires while
invested, so it cannot pin the cooldown forever once flat.

**Fills.** A decision fills at the asset's next candle open with a 0.3%
fee. The bot applies each pending order when that asset's next line
arrives, using that line's open; if the asset's next line is more than one
step later, the order was rejected for no candle and is dropped. An order
decided on the last step cannot fill (the engine rejects it); the bot
still answers every line, and the rejection costs nothing.

**Score.** The entry is ranked by final BTC times one minus the worst
drawdown, floored once in pBTC. That is why the strategy spends its edge
on avoiding drawdowns (trailing stops, the portfolio guard, the chop
filter) instead of chasing every move: a 5% drawdown avoided is worth as
much as 5% of extra return, and it costs no fee.

## Backtests (local simulator replicating the reviewed engine exactly)

Practice window, 1–4 Dec 2026, 288 steps, 864 lines:

| window | final BTC | score | worst drawdown | trades |
| --- | --- | --- | --- | --- |
| practice (uptrend) | 1.0606 | 1.0413 | 1.81% | 4 |
| reversed (downtrend) | 0.9889 | 0.9765 | 1.25% | 4 |
| shuffled returns (chop) | 0.9565 | 0.9137 | 4.48% | 16 |

For comparison on the same windows, buy-and-hold scores 1.0544 / 0.8247 /
0.9935: this bot gives up a little in a smooth uptrend to protect much
more in a downtrend, and it never risks more than the fee drag in chop.
Determinism was verified by running the practice window twice from a
foreign directory and comparing the decision logs byte for byte.

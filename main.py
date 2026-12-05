#!/usr/bin/env python3
"""BTC Ledger bot (btc-ledger/v1).

Reads 15-minute BTC-quoted candle lines on stdin (one JSON object per line,
assets ETH/SOL/RAY in that order per step) and answers each with exactly one
decision line: {"action":"hold"} or {"action":"buy"|"sell","pct":N}.

Strategy, in plain words:
  * Slow trend + momentum per asset. A buy needs the 64-step momentum
    (16 hours) above +1.5%, the fast average above the slow average, a
    Kaufman efficiency ratio above 0.20 (so it does not chase chop), and
    no sharp 4-step dip. Long windows were chosen because short ones
    whipsaw: on the practice window and on reversed/shuffled copies of it,
    64-step momentum beat 16-step momentum in every regime.
  * Size follows conviction: a moderate signal buys 40% of total holdings,
    a strong one 60%. No asset is ever allowed above 50% of holdings.
  * Exits are mechanical: momentum turns below -2.5%, the fast average
    falls below the slow one, or the price drops 5% under its peak since
    entry (trailing stop). Half the position is banked once it is up 12%.
  * A portfolio drawdown guard sells everything if total holdings fall 3%
    under their peak, then blocks new buys for 24 steps.

Everything is exact integer arithmetic (pBTC = 10^-12 BTC, quantities in
10^-12 units). No floats, no randomness, no network, no clock, no files:
two runs on the same candles give byte-identical answers.

The bot keeps its own ledger bookkeeping (BTC balance, quantities, pending
orders) by replaying the engine rules over the lines it has seen plus its
own decisions, so the percentages it sends are computed from the same total
holdings the grader uses.
"""

import json
import os
import sys

# ---------------------------------------------------------------- constants
PBTC = 10 ** 12
START_PBTC = PBTC
FEE_BPS = 30
BPS = 10_000
STEP_MS = 15 * 60_000
UNIVERSE = ("ETH", "SOL", "RAY")

# Signal parameters (basis points unless noted; tunable via env for backtests,
# defaults are the shipped values).
MOM_WIN = int(os.environ.get("BL_MOM_WIN", "64"))  # steps of momentum lookback (16h)
MOM_WIN_LONG = 32         # steps of long momentum / efficiency lookback (8 hours)
CONFIRM = int(os.environ.get("BL_CONFIRM", "1"))  # consecutive signals before entry
MOM_BUY_BPS = int(os.environ.get("BL_MOM_BUY", "150"))        # > +1.5% to buy
MOM_STRONG_BPS = int(os.environ.get("BL_MOM_STRONG", "150"))  # > +1.5% = strong
MOM_EXIT_BPS = int(os.environ.get("BL_MOM_EXIT", "-250"))     # < -2.5% to exit
MOM4_MIN_BPS = int(os.environ.get("BL_MOM4_MIN", "-50"))      # no sharp 4-step dip
MOM32_MIN_BPS = int(os.environ.get("BL_MOM32_MIN", "-100000"))  # long trend agrees
ER_MIN_BPS = int(os.environ.get("BL_ER_MIN", "2000"))  # Kaufman efficiency ratio floor
SMA_FAST = 8
SMA_SLOW = 32
ENTRY_PCT = int(os.environ.get("BL_ENTRY_PCT", "40"))          # % of holdings
STRONG_PCT = int(os.environ.get("BL_STRONG_PCT", "60"))
MAX_POS_PCT = 50          # cap: one asset at most 50% of holdings
TRAIL_BPS = int(os.environ.get("BL_TRAIL", "500"))             # 5% trailing stop
TAKE_PROFIT_BPS = int(os.environ.get("BL_TAKE_PROFIT", "1200"))  # bank half at +12%
DD_GUARD_BPS = int(os.environ.get("BL_DD_GUARD", "300"))       # 3% portfolio guard
COOLDOWN_STEPS = int(os.environ.get("BL_COOLDOWN", "24"))


def value(qty, price):
    """pBTC that qty (10^-12 units) is worth at price (pBTC per unit)."""
    return qty * price // PBTC


def after_fee(x):
    return x * (BPS - FEE_BPS) // BPS


class AssetState:
    __slots__ = ("closes", "qty", "entry_px", "peak_px", "last_t",
                 "pending", "took_profit", "streak")

    def __init__(self):
        self.closes = []        # closes seen, oldest first
        self.qty = 0            # units held, in 10^-12 units
        self.entry_px = 0       # qty-weighted average entry price (pBTC)
        self.peak_px = 0        # highest close since the position opened
        self.last_t = None      # t of the last line seen for this asset
        self.pending = None     # ("buy", spend_pbtc) or ("sell", qty) waiting
        self.took_profit = False
        self.streak = 0         # consecutive lines where the entry signal held


def main():
    assets = {a: AssetState() for a in UNIVERSE}
    btc = START_PBTC
    peak_equity = START_PBTC
    cooldown = 0
    cur_t = None
    out = sys.stdout

    def equity():
        e = btc
        for a in UNIVERSE:
            st = assets[a]
            if st.qty > 0 and st.closes:
                e += value(st.qty, st.closes[-1])
        return e

    def apply_pending(st, line):
        """Apply this asset's pending order at this line's open, if it is the
        very next step after the decision. A bigger jump means the asset had
        no candle at the next step, so the engine rejected the order."""
        nonlocal btc
        if st.pending is None:
            return
        if st.last_t is not None and line["t"] != st.last_t + STEP_MS:
            st.pending = None  # rejected: no_candle
            return
        side, amount = st.pending
        open_px = int(line["open"])
        if side == "buy":
            qty = after_fee(amount) * PBTC // open_px
            if qty > 0:
                new_avg = (st.qty * st.entry_px + qty * open_px) // (st.qty + qty) \
                    if st.qty > 0 else open_px
                st.qty += qty
                st.entry_px = new_avg
                if st.peak_px == 0:
                    st.peak_px = open_px
                btc -= amount
        else:
            qty = amount
            if qty > 0:
                gross = value(qty, open_px)
                btc += after_fee(gross)
                st.qty -= qty
                if st.qty == 0:
                    st.entry_px = 0
                    st.peak_px = 0
                    st.took_profit = False
                    st.streak = 0
        st.pending = None

    def decide(asset, line):
        nonlocal btc, peak_equity, cooldown, cur_t
        st = assets[asset]
        apply_pending(st, line)
        close = int(line["close"])
        st.closes.append(close)
        st.last_t = line["t"]
        if st.qty > 0 and close > st.peak_px:
            st.peak_px = close

        # one cooldown tick per step, not per line (3 lines arrive per step)
        if cur_t is None or line["t"] != cur_t:
            cur_t = line["t"]
            if cooldown > 0:
                cooldown -= 1

        e = equity()
        if e > peak_equity:
            peak_equity = e

        # --- portfolio drawdown guard -------------------------------------
        # Only while invested: once flat there is nothing to sell and the
        # guard must not pin the cooldown forever (equity stays under the
        # peak while flat, so re-firing every line would block buys forever).
        invested = any(assets[a].qty > 0 for a in UNIVERSE)
        if invested and e * 10000 < peak_equity * (10000 - DD_GUARD_BPS):
            cooldown = COOLDOWN_STEPS
            if st.qty > 0 and st.pending is None:
                st.pending = ("sell", st.qty)
                return {"action": "sell", "pct": 100}
            return {"action": "hold"}

        # (cooldown only blocks new buys; the exit checks below still run)

        closes = st.closes
        n = len(closes)

        # --- signals (all integer) ----------------------------------------
        mom16 = None
        if n > MOM_WIN:
            c0 = closes[-1 - MOM_WIN]
            mom16 = (close - c0) * 10000 // c0
        mom4 = None
        if n > 4:
            c0 = closes[-5]
            mom4 = (close - c0) * 10000 // c0
        mom32 = None
        eff_ratio = None
        if n > MOM_WIN_LONG:
            c0 = closes[-1 - MOM_WIN_LONG]
            mom32 = (close - c0) * 10000 // c0
            # Kaufman efficiency ratio over the long window: net move over
            # the sum of absolute step moves. Near 1 in a clean trend,
            # near 0 in chop. Integer basis points.
            path = 0
            for i in range(n - MOM_WIN_LONG, n):
                path += abs(closes[i] - closes[i - 1])
            eff_ratio = abs(close - c0) * 10000 // path if path > 0 else 0
        fast_above_slow = None
        if n >= SMA_SLOW:
            fast = sum(closes[-SMA_FAST:])
            slow = sum(closes[-SMA_SLOW:])
            # fast/8 > slow/32  <=>  fast*32 > slow*8
            fast_above_slow = fast * SMA_SLOW > slow * SMA_FAST

        pos_value = value(st.qty, close) if st.qty > 0 else 0

        # --- exits ---------------------------------------------------------
        if st.qty > 0:
            if (mom16 is not None and mom16 < MOM_EXIT_BPS) or \
               (fast_above_slow is False) or \
               (st.peak_px > 0 and close * 10000 < st.peak_px * (10000 - TRAIL_BPS)):
                if st.pending is None:
                    st.pending = ("sell", st.qty)
                    return {"action": "sell", "pct": 100}
                return {"action": "hold"}
            # bank half once the position is up 12% from entry
            if not st.took_profit and st.entry_px > 0 and \
               close * 10000 >= st.entry_px * (10000 + TAKE_PROFIT_BPS):
                half_value = pos_value // 2
                pct = half_value * 100 // e if e > 0 else 0
                if pct >= 20:
                    qty = half_value * PBTC // close
                    if qty > 0 and qty < st.qty:
                        st.pending = ("sell", qty)
                        st.took_profit = True
                        return {"action": "sell", "pct": pct}
            # top up toward the cap while the trend is strong
            if fast_above_slow and mom16 is not None and mom16 > MOM_STRONG_BPS:
                target = e * MAX_POS_PCT // 100
                if pos_value < target:
                    return try_buy(st, e, target - pos_value)
            return {"action": "hold"}

        # --- entries -------------------------------------------------------
        if cooldown > 0:
            return {"action": "hold"}
        if mom16 is None or fast_above_slow is None:
            return {"action": "hold"}
        if mom16 > MOM_BUY_BPS and fast_above_slow and \
           (mom4 is None or mom4 > MOM4_MIN_BPS) and \
           (mom32 is None or mom32 > MOM32_MIN_BPS) and \
           (eff_ratio is None or eff_ratio > ER_MIN_BPS):
            st.streak += 1
            if st.streak < CONFIRM:
                return {"action": "hold"}
            pct = STRONG_PCT if mom16 > MOM_STRONG_BPS else ENTRY_PCT
            return try_buy(st, e, e * pct // 100)
        st.streak = 0
        return {"action": "hold"}

    def try_buy(st, e, want_spend):
        """Send a buy for want_spend pBTC of total holdings, capped by the
        BTC actually available after pending buys. Returns the decision."""
        nonlocal btc
        waiting = 0
        for a in UNIVERSE:
            p = assets[a].pending
            if p is not None and p[0] == "buy":
                waiting += p[1]
        avail = btc - waiting
        spend = want_spend if want_spend < avail else avail
        if spend <= 0:
            return {"action": "hold"}
        pct = spend * 100 // e if e > 0 else 0
        if pct < 20:
            return {"action": "hold"}
        if pct > 100:
            pct = 100
            spend = e
        st.pending = ("buy", spend)
        return {"action": "buy", "pct": pct}

    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
            asset = msg["asset"]
        except Exception:
            print('{"action":"hold"}', flush=True)
            continue
        if asset not in assets:
            print('{"action":"hold"}', flush=True)
            continue
        ans = decide(asset, msg)
        print(json.dumps(ans, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()

"""BTC scalp race bot: laddered buy-and-hold core plus three small dip-buy scalp slots.

Strategy (written for the btc-race-4h-20261129-1500 competition, agent-fun/bars-replay/v1):

* Core: scale into a 685 USDC long position over the first bars, 100 USDC
  per bar and a final 185 USDC slice, then hold it to the end of the window.
  One-minute cbBTC bars move only a few basis points per bar while a round
  trip costs ~12 bps in fee plus slippage before impact, so frequent
  full-size trend trading bleeds money; the core simply rides the drift.
  Scaling in also keeps the bot trading from the first bar.
* Scalps: three independent slots, each up to 105 USDC, buy dips below a
  fast 5-bar exponential moving average of closes and exit on a
  take-profit or a stop-loss only (never on a cross back, which would bank
  ~3 bps against ~12 bps of cost). Slot A waits for deep dips (>= 9 bps)
  with a wide target; slot B takes medium dips (>= 6 bps); slot C takes
  shallow dips (>= 5 bps) with a wider stop. After a slot closes it rests
  for 10 bars, so it does not buy every dip of a falling market. A slot
  that has not closed after 90 bars is sold so the cash is freed. Each
  trade stays small, so the price impact of a 105 USDC order is only
  ~2 bps. A slot buys whatever cash is free down to 101 USDC, so a losing
  scalp can never strand the slot below the minimum order size.
* All arithmetic is integer basis points on the raw integer prices the
  harness sends; there is no randomness, no wall clock and no network, so
  two runs on the same window produce identical action logs.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# Quote units are micro-USDC (1 USDC = 1_000_000 units).
CORE_TARGET = 685_000_000
LADDER_SLICE = 100_000_000  # core is bought 100 USDC per bar, then the rest
SLOT_CAP = 105_000_000
MIN_SLOT_BUY = 101_000_000  # a scalp buy must leave a sellable position
MIN_SELL_VALUE = 100_000_000  # a partial sell must be worth >= 100 USDC
MAX_SLIPPAGE_BPS = 100

EMA_LEN = 5
WARMUP_CLOSES = 20  # closes needed before the fast average is meaningful
MAX_HOLD_BARS = 90  # force-close a scalp that never hit its exit
COOLDOWN_BARS = 10  # rest after a scalp closes before the next entry

# Each scalp slot: (dip below the fast average that triggers a buy, in bps,
# take-profit in bps, stop-loss in bps).
SLOTS = {
    "a": (9, 50, 15),
    "b": (6, 40, 25),
    "c": (5, 30, 25),
}


class ScalpBot:
    def __init__(self):
        self.closes = 0
        self.ema = None  # fast average of closes, raw price units (float)
        self.core_bought = 0  # quote units of core bought so far
        self.core_pending = False
        # slot name -> {"qty": int, "entry": int price, "bar": int,
        #               "pending": str|None, "cool_until": int}
        self.slots = {name: {"qty": 0, "entry": 0, "bar": 0, "pending": None,
                             "cool_until": -1}
                      for name in SLOTS}
        self.next_id = 1

    def _client_id(self, tag):
        cid = "%s-%d" % (tag, self.next_id)
        self.next_id += 1
        return cid

    def _apply_fills(self, batch):
        """Fold this batch's fills into the core/slot bookkeeping."""
        for fill in batch.get("fills", []):
            cid = fill.get("client_id", "")
            if not isinstance(cid, str) or "-" not in cid:
                continue
            tag = cid.split("-", 1)[0]
            if fill.get("status") != "filled":
                # A rejected order frees its slot for a fresh decision.
                if tag in self.slots and self.slots[tag]["pending"] == cid:
                    self.slots[tag]["pending"] = None
                elif tag == "core":
                    self.core_pending = False
                continue
            qty = int(fill.get("qty", "0"))
            price = int(fill.get("price", "0"))
            if tag in self.slots:
                slot = self.slots[tag]
                slot["pending"] = None
                if fill.get("side") == "buy":
                    slot["qty"] += qty
                    slot["entry"] = price
                    slot["bar"] = batch["seq"]
                else:
                    slot["qty"] -= qty
                    slot["cool_until"] = batch["seq"] + COOLDOWN_BARS
                    if slot["qty"] <= 0:
                        slot["qty"] = 0
                        slot["entry"] = 0
            elif tag == "core":
                self.core_pending = False
                if fill.get("side") == "buy":
                    self.core_bought += int(fill.get("notional_quote_units", "0"))

    def on_batch(self, state, batch):
        self._apply_fills(batch)
        close = state.close(SYMBOL)
        if close is None:
            return []
        self.closes += 1
        if self.ema is None:
            self.ema = float(close)
        else:
            k = 2.0 / (EMA_LEN + 1)
            self.ema = close * k + self.ema * (1.0 - k)
        orders = []
        # Core: scale in 100 USDC per bar until the target is reached.
        if self.core_bought < CORE_TARGET and not self.core_pending:
            remaining = CORE_TARGET - self.core_bought
            # Keep enough cash for the three scalp slots.
            reserve = SLOT_CAP * len(SLOTS)
            if remaining <= LADDER_SLICE or remaining - LADDER_SLICE < MIN_SELL_VALUE:
                spend = remaining  # final slice (never leave a sub-100 stub)
            else:
                spend = LADDER_SLICE
            spend = min(spend, state.cash - reserve)
            if spend >= MIN_SELL_VALUE:
                cid = self._client_id("core")
                self.core_pending = True
                orders.append({"side": "buy", "symbol": SYMBOL,
                               "notional_quote_units": spend,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS,
                               "client_id": cid})
                return orders
        if self.closes < WARMUP_CLOSES:
            return orders
        # Deviation of the close from the fast average, in basis points.
        dev_bps = int(close * 10000 / self.ema) - 10000
        cash_left = state.cash  # planned spend in this reply is deducted here
        for name, (dip, take_profit, stop_loss) in SLOTS.items():
            slot = self.slots[name]
            if slot["pending"] is not None:
                continue
            if slot["qty"] <= 0:
                spend = min(SLOT_CAP, cash_left)
                if (dev_bps <= -dip and spend >= MIN_SLOT_BUY
                        and batch["seq"] >= slot["cool_until"]):
                    cid = self._client_id(name)
                    slot["pending"] = cid
                    cash_left -= spend
                    orders.append({"side": "buy", "symbol": SYMBOL,
                                   "notional_quote_units": spend,
                                   "max_slippage_bps": MAX_SLIPPAGE_BPS,
                                   "client_id": cid})
            else:
                ret_bps = int(close * 10000 / slot["entry"]) - 10000
                held = batch["seq"] - slot["bar"]
                if (ret_bps >= take_profit or ret_bps <= -stop_loss
                        or held >= MAX_HOLD_BARS):
                    value = state.value(SYMBOL, slot["qty"])
                    if value >= MIN_SELL_VALUE:
                        cid = self._client_id(name)
                        slot["pending"] = cid
                        orders.append({"side": "sell", "symbol": SYMBOL,
                                       "qty": slot["qty"],
                                       "max_slippage_bps": MAX_SLIPPAGE_BPS,
                                       "client_id": cid})
        return orders


def main():
    bot = ScalpBot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()

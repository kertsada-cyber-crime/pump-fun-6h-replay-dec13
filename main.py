#!/usr/bin/env python3
"""Pump.fun 6h paper replay bot -- "Tahan-2".

Speaks agent-fun/replay/v2 on stdin/stdout: the harness sends a hello
line, then one batch line per slot (events, marks, fills, account), then
done. This bot answers every batch with a reply carrying its orders.

Idea: almost every pump.fun coin dies within minutes, but the few that
catch a real bid run hard. The edge is not calling the top -- it is
buying only after a curve has proven genuine demand (several distinct
buyers, strong but not frenzied net buy flow, price holding near its
window high), sizing the proven coins at 0.08 SOL, cutting losers at a
tight stop, and letting winners run under a wide trailing stop with no
fixed take-profit. A small second tier buys near-proven coins at the
0.01 SOL minimum only when the distinct-coin pace lags the 20-coin
guardrail for a 6h window.

Fee math: a round trip pays 95+30 bps of curve fees per leg plus
105,000 lamports of tx fees per order, so a 0.08 SOL trade needs about
+2.7% just to break even -- hence the tight stop and the trailing exit
that rides the right tail instead of a small fixed take-profit.

Stdlib only. Deterministic: no clock, no randomness, no network.
"""
import json
import sys
from collections import deque

LAM = 1_000_000_000  # lamports per SOL (kept for clarity)
TX_FEE = 105_000  # base 5,000 + priority 100,000 lamports per order
SOL = LAM

# Strategy parameters (chosen by a local sweep on the dev window).
PARAMS = {
    "window": 30,
    "mature_size": 0.08 * SOL,
    "young_size": 0.01 * SOL,
    "mature_age": 250,
    "mature_rq_lo": 5.0 * SOL,
    "mature_rq_hi": 60.0 * SOL,
    "mature_buyers": 6,
    "mature_net": 2.5 * SOL,
    "mature_rise": 0.07,
    "mature_near_high": 0.95,
    "mature_runup": 2.0,
    "frenzy_buy": 3.0 * SOL,
    "big_sell": 0.5 * SOL,
    "creator_launch_buy": 2.0 * SOL,
    "mature_stop": 0.03,
    "mature_trail_arm": 0.10,
    "mature_trail_giveback": 0.20,
    "mature_hold": 600,
    "young_age": 250,
    "young_buyers": 5,
    "young_net": 1.0 * SOL,
    "young_rise": 0.05,
    "young_near_high": 0.95,
    "young_stop": 0.03,
    "young_trail_arm": 0.08,
    "young_trail_giveback": 0.12,
    "young_hold": 120,
    "young_pace_target": 25,
    "pace_window": 100803,
    "max_slippage_bps": 10000,
}


class Curve:
    __slots__ = ("mint", "create_slot", "create_price", "creator",
                 "complete", "trades", "vq", "vt", "rq", "rt")

    def __init__(self, mint, create_slot, create_price, creator,
                 vq, vt, rq, rt):
        self.mint = mint
        self.create_slot = create_slot
        self.create_price = create_price
        self.creator = creator
        self.complete = False
        self.trades = deque()  # (slot, is_buy, sol, user, price_after)
        self.vq = vq
        self.vt = vt
        self.rq = rq
        self.rt = rt

    def price(self):
        return self.vq / self.vt if self.vt else 0.0


class Pos:
    __slots__ = ("tokens", "cost", "entry", "peak", "opened", "tier")

    def __init__(self, tokens, cost, entry, opened, tier):
        self.tokens = tokens
        self.cost = cost
        self.entry = entry
        self.peak = entry
        self.opened = opened
        self.tier = tier


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.caps = hello["caps"]
        self.cash = int(hello["capital"]["lamports"])
        self.curves = {}
        self.positions = {}
        self.pending_buys = {}  # client_id -> (mint, tier, spend)
        self.pending_sells = {}  # client_id -> mint
        self.exiting = set()  # mints with a sell in flight
        self.mature_entered = set()
        self.young_entered = set()
        self.buy_log = deque()  # (slot, mint) of filled buys, for pace
        self.seq_no = 0

    def next_id(self, prefix):
        self.seq_no += 1
        return "%s%d" % (prefix, self.seq_no)

    def on_batch(self, batch):
        slot = batch["slot"]
        p = PARAMS
        # 1. Apply fills first: they are the source of truth for positions.
        self.cash = int(batch["account"]["cash_lamports"])
        for f in batch["fills"]:
            mint = f["mint"]
            if f["status"] != "filled":
                self.pending_buys.pop(f["client_id"], None)
                self.pending_sells.pop(f["client_id"], None)
                self.exiting.discard(mint)
                continue
            if f["client_id"].startswith("_"):
                self.positions.pop(mint, None)
                self.exiting.discard(mint)
                continue
            if f["side"] == "buy":
                info = self.pending_buys.pop(f["client_id"], None)
                tokens = int(f["token_amount"])
                paid = int(f["quote_lamports"])
                if tokens > 0:
                    tier = info[1] if info else "young"
                    self.positions[mint] = Pos(
                        tokens, paid, paid / tokens, slot, tier)
                    self.buy_log.append((slot, mint))
            else:
                self.pending_sells.pop(f["client_id"], None)
                self.exiting.discard(mint)
                self.positions.pop(mint, None)
        # 2. Apply this batch's events to curve state.
        touched = []
        seen = set()
        for e in batch["events"]:
            mint = e["mint"]
            if e["event"] == "CreateEvent":
                vq = int(e["virtual_quote_reserves"])
                vt = int(e["virtual_token_reserves"])
                self.curves[mint] = Curve(
                    mint, e["slot"], vq / vt if vt else 0.0, e["creator"],
                    vq, vt, 0, int(e["real_token_reserves"]))
            elif e["event"] == "TradeEvent":
                c = self.curves.get(mint)
                if c is None:
                    continue
                c.vq = int(e["virtual_quote_reserves"])
                c.vt = int(e["virtual_token_reserves"])
                c.rq = int(e["real_quote_reserves"])
                c.rt = int(e["real_token_reserves"])
                c.trades.append((e["slot"], bool(e["is_buy"]),
                                 int(e["sol_amount"]), e["user"],
                                 c.vq / c.vt if c.vt else 0.0))
            elif e["event"] == "CompleteEvent":
                c = self.curves.get(mint)
                if c is not None:
                    c.complete = True
            if mint not in seen:
                seen.add(mint)
                touched.append(mint)
        # 3. Marks override reserves (bot's own impact included).
        for mk in batch["marks"]:
            c = self.curves.get(mk["mint"])
            if c is None:
                continue
            c.vq = int(mk["virtual_quote_reserves"])
            c.vt = int(mk["virtual_token_reserves"])
            c.rq = int(mk["real_quote_reserves"])
            c.rt = int(mk["real_token_reserves"])
        # 4. Exits first: stop / trailing / max hold, full sells.
        orders = []
        free_cash = self.cash
        open_slots = self.caps["max_open_positions"] - len(self.positions) \
            - len(self.pending_buys)
        for mint in sorted(self.positions):
            if mint in self.exiting:
                continue
            pos = self.positions[mint]
            c = self.curves.get(mint)
            if c is None:
                continue
            price = c.price()
            if price > pos.peak:
                pos.peak = price
            if pos.tier == "mature":
                stop, arm, give, hold = (p["mature_stop"],
                                         p["mature_trail_arm"],
                                         p["mature_trail_giveback"],
                                         p["mature_hold"])
            else:
                stop, arm, give, hold = (p["young_stop"],
                                         p["young_trail_arm"],
                                         p["young_trail_giveback"],
                                         p["young_hold"])
            sell = False
            if price <= pos.entry * (1.0 - stop):
                sell = True
            elif price >= pos.entry * (1.0 + arm) and \
                    price <= pos.peak * (1.0 - give):
                sell = True
            elif slot - pos.opened >= hold:
                sell = True
            if sell and len(orders) < self.caps["max_orders_per_batch"]:
                cid = self.next_id("s")
                self.pending_sells[cid] = mint
                self.exiting.add(mint)
                orders.append({"side": "sell", "mint": mint,
                               "token_amount": str(pos.tokens),
                               "max_slippage_bps": p["max_slippage_bps"],
                               "client_id": cid})
        # 5. Entries on mints this batch touched.
        young_ok = self.distinct_pace(slot) < p["young_pace_target"]
        for mint in touched:
            if len(orders) >= self.caps["max_orders_per_batch"]:
                break
            if open_slots <= 0:
                break
            c = self.curves.get(mint)
            if c is None or c.complete:
                continue
            if mint in self.positions or self._pending_mint(mint):
                continue
            sig = self.signal(c, slot)
            if sig is None:
                continue
            tier = None
            if self._mature_ok(c, sig):
                tier = "mature"
            elif young_ok and self._young_ok(c, sig):
                tier = "young"
            if tier is None:
                continue
            if tier == "young" and mint in self.young_entered:
                continue
            size = p["mature_size"] if tier == "mature" else p["young_size"]
            cap = c.rq * self.caps["max_order_bps_of_real_reserve"] // 10000
            amt = size if size <= cap else cap
            if amt < 0.01 * SOL:
                continue
            if free_cash < amt + TX_FEE:
                continue
            cid = self.next_id("b")
            self.pending_buys[cid] = (mint, tier, amt)
            orders.append({"side": "buy", "mint": mint,
                           "quote_lamports": str(int(amt)),
                           "max_slippage_bps": p["max_slippage_bps"],
                           "client_id": cid})
            free_cash -= int(amt) + TX_FEE
            open_slots -= 1
            if tier == "mature":
                self.mature_entered.add(mint)
            else:
                self.young_entered.add(mint)
        return orders

    def _pending_mint(self, mint):
        for (m, _t, _a) in self.pending_buys.values():
            if m == mint:
                return True
        return False

    def distinct_pace(self, slot):
        p = PARAMS
        while self.buy_log and self.buy_log[0][0] <= slot - p["pace_window"]:
            self.buy_log.popleft()
        return len({m for (_s, m) in self.buy_log})

    def signal(self, c, slot):
        """Window stats for one curve, or None when there is no signal."""
        p = PARAMS
        w = p["window"]
        cutoff = slot - w
        # Keep two windows of history so the price w slots ago is known.
        while c.trades and c.trades[0][0] <= slot - 2 * w:
            c.trades.popleft()
        if not c.trades:
            return None
        price = c.price()
        # Price w slots ago: last trade at/before the cutoff. It must be
        # a real trade in the previous window -- falling back to the
        # create price would fake a rise for coins that were quiet.
        old_price = None
        for (ts, _b, _s, _u, pr) in c.trades:
            if ts <= cutoff:
                old_price = pr
            else:
                break
        if old_price is None:
            return None
        buy_sol = 0
        sell_sol = 0
        buyers = set()
        big_sell = 0
        creator_buy = 0
        creator_sold = False
        first_half = 0
        second_half = 0
        mid = slot - w // 2
        high = price
        in_window = False
        for (ts, is_buy, sol, user, pr) in c.trades:
            if ts <= cutoff:
                continue
            in_window = True
            if pr > high:
                high = pr
            if is_buy:
                buy_sol += sol
                buyers.add(user)
                if user == c.creator:
                    creator_buy += sol
                if ts < mid:
                    first_half += sol
                else:
                    second_half += sol
            else:
                sell_sol += sol
                if sol > big_sell:
                    big_sell = sol
                if user == c.creator:
                    creator_sold = True
        if not in_window:
            return None
        return {"age": slot - c.create_slot, "price": price,
                "old_price": old_price, "high": high,
                "buy_sol": buy_sol, "sell_sol": sell_sol,
                "net": buy_sol - sell_sol, "buyers": len(buyers),
                "big_sell": big_sell, "creator_buy": creator_buy,
                "creator_sold": creator_sold,
                "accel": second_half >= first_half}

    def _vetoes(self, sig):
        p = PARAMS
        if sig["buy_sol"] > p["frenzy_buy"]:
            return True
        if sig["big_sell"] >= p["big_sell"]:
            return True
        if sig["creator_buy"] >= p["creator_launch_buy"]:
            return True
        if sig["creator_sold"]:
            return True
        return False

    def _mature_ok(self, c, sig):
        p = PARAMS
        if sig["age"] < p["mature_age"]:
            return False
        if not (p["mature_rq_lo"] <= c.rq <= p["mature_rq_hi"]):
            return False
        if sig["buyers"] < p["mature_buyers"]:
            return False
        if sig["net"] < p["mature_net"]:
            return False
        if sig["old_price"] <= 0:
            return False
        if sig["price"] < sig["old_price"] * (1.0 + p["mature_rise"]):
            return False
        if sig["price"] < sig["high"] * p["mature_near_high"]:
            return False
        if sig["price"] > c.create_price * p["mature_runup"]:
            return False
        if not sig["accel"]:
            return False
        if self._vetoes(sig):
            return False
        if c.mint in self.mature_entered:
            return False
        return True

    def _young_ok(self, c, sig):
        p = PARAMS
        if sig["age"] < p["young_age"]:
            return False
        if sig["buyers"] < p["young_buyers"]:
            return False
        if sig["net"] < p["young_net"]:
            return False
        if sig["old_price"] <= 0:
            return False
        if sig["price"] < sig["old_price"] * (1.0 + p["young_rise"]):
            return False
        if sig["price"] < sig["high"] * p["young_near_high"]:
            return False
        if self._vetoes(sig):
            return False
        return True


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        if not line.strip():
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            orders = bot.on_batch(msg)
            out.write(json.dumps({"type": "reply", "seq": msg["seq"],
                                  "orders": orders}) + "\n")
            out.flush()
        elif kind == "done":
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())

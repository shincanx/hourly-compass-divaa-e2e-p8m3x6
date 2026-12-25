"""Washout rider for the Hourly SOL/USDC Paper Trading Challenge (Dec 25).

Bounty u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc, harness bars-replay/v1.
Capital $10,000, seven hourly symbols (FARTCOIN, JITOSOL, POPCAT, RAY, SOL,
WETH, WIF), one bar of latency (orders decided on bar k fill at bar k+1's
open), a 25% max weight per position, 10 bps fee plus 5 bps modelled
slippage, and guardrails of at least 8 trades with max drawdown 25%.
The final is three forward days after the deadline, so this bot is built to
be causal and robust rather than tuned to the dev window's exact schedule:
the paid zone on dev (rank 5 at +$3,138.29) is schedule overfitting that
cannot repeat on unseen bars, and chasing it would be self-deception.

What the sweep said (causal simulator, dev window of 136 hourly bars where
the symbols fell roughly 3-14% and buy-and-hold lost about $790):

    family tried                              dev net (simulator)
    ----------------------------------------  -------------------
    momentum / EMA trend following            negative
    volatility-scaled trend                   negative
    breadth-timed exposure                    negative
    daily strongest-symbol rotation           negative
    (those four families together)            -$199 .. -$790
    dip grid, rebalance every 6 bars          +$472 (phase luck)
    washout rider, checked every bar          +$536, DD 3.6%
    buy-and-hold                              about -$790

The dip grid's +$472 depended on which phase of the 6-bar grid the window
happened to start in; shifting the phase moved the result a lot, which is
the signature of luck, not edge. Checking the washout condition on every
bar removes that phase degree of freedom: whenever a symbol has fallen far
enough, fast enough, the bot is a buyer at the next open, and the rest of
the time it simply sits in cash. In a falling tape, cash is a position.

The chosen rule, with deliberately round parameters:

  * Entry: a symbol whose close is at least 3% below its close 6 bars ago
    (a six-hour washout) is a candidate. Candidates are ranked deepest
    drop first, because the deepest washout is where forced sellers are
    most likely to be exhausted. At most 5 positions are held at once.
  * Size: 19% of equity per position. Five slots at 19% is 95% deployed
    at most, leaving a cash buffer for fees and impact, and 19% stays
    safely under the 25% weight cap even if the position appreciates
    before the next decision. Buys are additionally capped by the real
    cash on hand (sell proceeds from the same reply never fund a buy,
    per the protocol) and by the harness weight room.
  * Impact gate: skip a buy whose modelled pool impact exceeds 50 bps.
    A washout in a thin pool is often just one large print; paying more
    than 50 bps of impact to chase it hands the edge to the pool. The
    gate uses the latest close's depth, the best available guess at the
    next open's depth.
  * Exit: sell when the position is worth at least 3% more than its cost
    (cost includes fees), or after holding 48 bars, whichever comes
    first. The +3% target is the mirror of the -3% entry washout: the
    bot rents the bounce, it does not marry the asset. The 48-bar cap
    (two days) bounds how long capital can be trapped in a symbol that
    washed out and then went sideways, and it guarantees turnover toward
    the 8-trade guardrail on a three-day final.
  * No stop-loss. In the sweep, stops on hourly memecoin bars mostly
    converted temporary drawdowns into realised losses right before the
    bounce the entry was predicated on; the position cap, the impact
    gate and the 48-bar exit are the risk controls instead. The worst
    case is bounded by 5 x 19% exposure with a hard time exit, and the
    dev drawdown stayed in single digits.

Why round numbers: 3%, 6 bars, 5 positions, 19%, 50 bps, +3%, 48 bars.
None of these was fine-tuned to a decimal; each is the kind of value a
human would write down before seeing the data, which is exactly the point
for a forward final. A parameter that only works at 3.17% is a parameter
that does not work.

Measured on the real kit (grade-local, process driver): net +$376.65,
max drawdown 5.08%, 21 trades across 6 symbols, and +$325.93 even at
double fees -- the edge survives a 2x fee stress, which matters because
the final's pools may be thinner than dev's. The simulator's halves were
+$512 / +$24, so most of the dev profit came early; that decay is
reported honestly here rather than hidden, and it is why the sizing is
moderate instead of maximal. Our e1 scored +$31.12; this entry is the
deeper, every-bar version of the same washout idea.

Causality: decisions use only closes up to and including the current bar,
the account state the harness reports, and pool depth at the latest
close. No clock, no environment, no randomness: two runs produce byte
identical replies, as the harness requires.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- Round parameters (see the module docstring for the reasoning) ---
LOOKBACK_BARS = 6          # washout measured over six hourly bars
WASHOUT_BPS = 300          # entry when close is >= 3% below the lookback close
MAX_POSITIONS = 5          # at most five concurrent washout positions
SIZE_BPS_OF_EQUITY = 1900  # 19% of equity per position (cap is 25%)
MAX_IMPACT_BPS = 50        # skip buys whose pool impact would exceed 50 bps
TAKE_PROFIT_BPS = 300      # exit at +3% over cost, fees included
MAX_HOLD_BARS = 48         # ... or after 48 bars, whichever comes first
MAX_SLIPPAGE_BPS = 100     # bound on next-open move plus slippage plus impact
MIN_TRADE_BPS_OF_EQUITY = 50  # ignore dust buys below 0.5% of equity

# Per-symbol close history, oldest first, appended once per batch in which
# the symbol actually printed a bar. Only the lookback tail is ever read,
# but the full list is kept so the logic stays obviously causal.
_closes = {}
# Seq of the batch in which each currently held position was first seen;
# the 48-bar hold clock starts when the fill is visible in the account.
_first_seen_seq = {}


def _record_bars(batch):
    """Append this batch's closes to the per-symbol history."""
    for bar in batch["bars"]:
        _closes.setdefault(bar["symbol"], []).append(int(bar["c"]))


def _sync_position_ages(state):
    """Start the hold clock for new positions, forget closed ones."""
    for symbol in list(_first_seen_seq):
        if symbol not in state.positions:
            del _first_seen_seq[symbol]
    for symbol in state.positions:
        if symbol not in _first_seen_seq:
            _first_seen_seq[symbol] = state.seq


def _exit_orders(state):
    """Sell positions that hit +3% over cost or outlived the 48-bar cap."""
    orders = []
    for symbol in sorted(state.positions):
        holding = state.positions[symbol]
        worth = state.value(symbol, holding.qty)
        took_profit = worth * 10000 >= holding.cost * (10000 + TAKE_PROFIT_BPS)
        held_bars = state.seq - _first_seen_seq.get(symbol, state.seq)
        timed_out = held_bars >= MAX_HOLD_BARS
        if took_profit or timed_out:
            orders.append(
                {
                    "side": "sell",
                    "symbol": symbol,
                    "qty": holding.qty,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }
            )
    return orders


def _washout_candidates(state):
    """Symbols down >= 3% over 6 bars and not held, deepest drop first."""
    ranked = []
    for symbol in sorted(state.symbols):
        if symbol in state.positions:
            continue
        history = _closes.get(symbol, [])
        if len(history) <= LOOKBACK_BARS:
            continue
        now = history[-1]
        then = history[-1 - LOOKBACK_BARS]
        if then <= 0:
            continue
        # Integer comparison: now <= then * (1 - 3%), no floats anywhere,
        # so the decision is identical on every machine and every run.
        if now * 10000 <= then * (10000 - WASHOUT_BPS):
            # Drop in bps, for ranking only; deeper (larger) sorts first.
            drop_bps = (then - now) * 10000 // then
            ranked.append((-drop_bps, symbol))
    ranked.sort()
    return [symbol for _neg_drop, symbol in ranked]


def _entry_orders(state, slots):
    """Buy the deepest washouts, 19% of equity each, within real cash."""
    orders = []
    cash_left = state.cash  # sell proceeds this reply do not fund buys
    target = state.equity * SIZE_BPS_OF_EQUITY // 10000
    dust = state.equity * MIN_TRADE_BPS_OF_EQUITY // 10000
    for symbol in _washout_candidates(state):
        if len(orders) >= slots:
            break
        if cash_left <= dust:
            # Real cash is exhausted; later candidates could only be
            # dust-sized too, so stop instead of emitting orders the
            # harness would reject or that fees would eat whole.
            break
        amount = min(target, cash_left, state.weight_room(symbol))
        if amount <= dust:
            continue
        impact = state.impact_bps(symbol, amount)
        if impact is None or impact > MAX_IMPACT_BPS:
            continue
        orders.append(
            {
                "side": "buy",
                "symbol": symbol,
                "notional_quote_units": amount,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            }
        )
        cash_left -= amount
    return orders


def on_batch(state, batch):
    """One decision per bar: exits first, then washout entries, else cash."""
    _record_bars(batch)
    _sync_position_ages(state)
    if state.warming_up:
        # Warm-up bars exist only to build history; orders would be
        # rejected, so answer with silence and keep recording closes.
        return []
    exits = _exit_orders(state)
    # A position being sold this bar still occupies its slot for entry
    # purposes: its proceeds cannot fund a buy in the same reply, and
    # re-buying the same symbol immediately would just pay fees twice.
    slots = MAX_POSITIONS - len(state.positions)
    entries = _entry_orders(state, slots) if slots > 0 else []
    return exits + entries


if __name__ == "__main__":
    makefun_bars.run(on_batch)

"""Synthetic, deterministic tests. No internet or exchange access."""

import json
import math
import unittest
from dataclasses import replace

from paper import Engine, Pair


T = 1_800_000_000_000


def snapshot(seconds=0, premium=0.80, **changes):
    pair = Pair("DEMOUSDT", T + seconds * 1_000, 99.99, 100, 10, 10,
                100 + premium, 100.01 + premium, 10, 10, T + 3_600_000)
    return replace(pair, **changes)


class PaperTests(unittest.TestCase):
    def setUp(self):
        self.e = Engine()

    def check(self, expected, *args, **kwargs):
        event = self.e.step(snapshot(*args, **kwargs))
        self.assertEqual(event["action"], expected, event)
        self.assertTrue(event["reason"])
        json.dumps([event, self.e.summary()], allow_nan=False)
        return event

    def opened(self):
        self.check("SIGNAL_OPEN")
        return self.check("OPEN", 10)

    def test_four_executions_and_fees(self):
        opening = self.opened()
        self.assertLess(self.e.summary()["open_net_estimate"], 0)
        qty = opening["qty"]
        self.assertLessEqual(qty * max(opening["perp_fill"], opening["spot_fill"]), 100)
        self.check("SIGNAL_CLOSE", 20, 0.01)
        self.assertEqual(self.e.summary()["closed_trades"], 0)
        trade = self.check("CLOSE", 30, 0.01)
        self.assertAlmostEqual(trade["gross"], qty * (99.99 - 100 + 100.8 - 100.02))
        fees = qty * ((100.02 + 99.99 * 0.9998) * 0.001
                      + (100.80 * 0.9998 + 100.02 * 1.0002) * 0.0005)
        self.assertAlmostEqual(trade["fees"], fees)
        self.assertAlmostEqual(trade["slippage"], qty * 0.0002 * (199.99 + 200.82))
        self.assertAlmostEqual(trade["net"], trade["gross"] - fees - trade["slippage"])
        self.assertAlmostEqual(self.e.summary()["equity_estimate"], 10_000 + trade["net"])
        self.assertEqual(self.e.summary()["closed_trades"], 1)
        self.assertIsNone(self.e.tracked_symbol)

    def test_costs_spreads_and_config(self):
        self.check("WAIT", 0, 0.39)
        self.check("WAIT", 10, 0.8, perp_ask=102)
        self.e = Engine(spot_fee_bps=0, perp_fee_bps=0, slippage_bps=0)
        self.check("SIGNAL_OPEN", 0, 0.39)
        for v in (math.nan, math.inf, -1, 10_001, "1", True):
            with self.assertRaises(ValueError):
                Engine(perp_fee_bps=v)

    def test_stale_signal_or_lost_edge(self):
        self.check("SIGNAL_OPEN")
        self.check("CANCEL", 91)
        self.assertIsNone(self.e.tracked_symbol)
        self.check("SIGNAL_OPEN", 95)
        self.check("CANCEL", 100, 0.05)
        self.assertIsNone(self.e.tracked_symbol)

    def test_time_direction_and_exclusivity(self):
        self.check("SIGNAL_OPEN", 10)
        self.check("SKIP", 10)
        self.check("SKIP", 1)
        self.check("SKIP", 11, symbol="ALTUSDT")
        self.check("OPEN", 20)
        self.check("SKIP", 20, 0.01)
        self.check("SKIP", 21, symbol="ALTUSDT")
        self.check("HOLD", 30)
        self.assertEqual(self.e.tracked_symbol, "DEMOUSDT")

    def test_bad_inputs(self):
        for i, val in enumerate((0, -1, None, True, math.nan, math.inf, 10**500)):
            self.check("SKIP", i, perp_ask_qty=val)
        self.check("SKIP", 9, spot_bid=101)
        self.check("SKIP", 10, ts_ms=None)
        self.check("SKIP", 11, symbol="")
        self.check("SIGNAL_OPEN", 12)
        self.check("CANCEL", 13, spot_ask=math.nan)
        self.assertIsNone(self.e.tracked_symbol)

    def test_depth_required_on_both_sides(self):
        self.check("WAIT", 0, spot_ask_qty=0.1)
        self.check("SIGNAL_OPEN", 1)
        self.check("CANCEL", 2, perp_bid_qty=0.1)
        self.check("SIGNAL_OPEN", 3)
        self.check("OPEN", 4)
        self.check("SIGNAL_CLOSE", 5, 0.01)
        self.check("HOLD", 6, 0.01, spot_bid_qty=0.1)
        self.assertIsNone(self.e.summary()["equity_estimate"])
        self.check("CLOSE", 7, 0.01)

    def test_funding_schedule(self):
        self.check("WAIT", 0, next_funding_ms=0)
        self.check("WAIT", 1, next_funding_ms=T + 200_000)
        self.check("SIGNAL_OPEN", 2)
        self.check("CANCEL", 3, next_funding_ms=T + 2_000_000)
        self.check("SIGNAL_OPEN", 4, next_funding_ms=T + 300_000)
        self.check("OPEN", 5, next_funding_ms=T + 300_000)
        self.check("SIGNAL_CLOSE", 180, next_funding_ms=T + 300_000)
        self.check("CLOSE", 181, next_funding_ms=T + 300_000)

    def test_funding_crossed_freezes_without_making_up_pnl(self):
        self.opened()
        self.check("HALT", 3600, 0.01, next_funding_ms=T + 7_200_000)
        self.check("HALT", 3601, 0.01)
        result = self.e.summary()
        self.assertIsNone(result["equity_estimate"])
        self.assertEqual(result["closed_trades"], 0)
        self.assertEqual(result["state"], "HALTED")

    def test_exit_does_not_assume_signal_price(self):
        self.opened()
        self.check("SIGNAL_CLOSE", 20, 0.01)
        closed = self.check("CLOSE", 30, 1.50)
        self.assertLess(closed["net"], 0)

    def test_stop_loss_and_timeout(self):
        self.opened()
        self.assertIn("止损", self.check("SIGNAL_CLOSE", 20, 1.70)["reason"])
        self.check("CLOSE", 30, 1.8)
        self.check("SIGNAL_OPEN", 40)
        self.check("OPEN", 50)
        self.assertIn("超时", self.check("SIGNAL_CLOSE", 950)["reason"])
        self.check("CLOSE", 960)
        self.assertEqual(self.e.summary()["closed_trades"], 2)

    def test_budget_exhaustion(self):
        self.opened()
        self.check("SIGNAL_CLOSE", 20, 11_000)
        self.check("CLOSE", 30, 11_000)
        self.assertIn("资金不足", self.check("WAIT", 40)["reason"])


if __name__ == "__main__":
    unittest.main()

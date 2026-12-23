"""用替身 API 对整个模拟路径做回归测试。"""

import argparse
import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from market import DataError
from pulse import Session, observe
from test_market import T, instrument, tick


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.now = T
        self.delta = 0.8
        self.lag = 0
        self.volume = "150000"
        self.settlement = T + 3_600_000
        self.session = Session()
        self.enterContext(patch("market.clock_ms", side_effect=lambda: self.now))
        self.api = self.enterContext(patch("market.get_data", side_effect=self.response))

    def response(self, kind, value):
        coin = "ABC"
        if kind == "instruments":
            return [instrument(coin, value)]
        if kind == "funding":
            return [dict(instId=value, ts=str(self.now), fundingTime=str(self.settlement))]
        if value == "SPOT":
            return [tick(coin, value, self.now - self.lag, bidPx="99.99", askPx="100")]
        return [tick(coin, value, self.now, bidPx=str(100 + self.delta),
                     askPx=str(100.01 + self.delta), volCcy24h=self.volume)]

    def step(self, expect, dt=10_000):
        self.now += dt
        record = self.session.tick()
        self.assertEqual(record["decision"]["action"], expect, record)
        json.dumps(record, allow_nan=False)
        return record

    def test_complete_four_frame_episode(self):
        self.step("SIGNAL_OPEN")
        self.step("OPEN")
        self.delta = 0.01
        self.step("SIGNAL_CLOSE")
        result = self.step("CLOSE")
        self.assertAlmostEqual(result["account"]["realized_net"], 0.3863473, places=6)
        self.assertEqual(result["account"]["closed_trades"], 1)
        self.assertEqual(result["account"]["state"], "FLAT")

    def test_reused_spot_quote_cancels_signal(self):
        self.step("SIGNAL_OPEN")
        self.lag = 1_000
        rec = self.step("CANCEL", 1_000)
        self.assertIn("重复", rec["data_error"])
        self.assertEqual(rec["account"]["state"], "FLAT")

    def test_no_fill_after_dropping_from_ranking(self):
        self.step("SIGNAL_OPEN")
        self.volume = "1"
        self.step("CANCEL")
        self.volume = "150000"
        self.step("SIGNAL_OPEN")
        self.step("OPEN")
        self.volume = "1"
        self.delta = 0.01
        self.step("SIGNAL_CLOSE")
        self.step("CLOSE")

    def test_gap_does_not_forge_close(self):
        self.step("SIGNAL_OPEN")
        self.step("OPEN")
        self.lag = 2_500
        result = self.step("FREEZE")
        self.assertIsNone(result["account"]["equity_estimate"])
        self.assertEqual(result["account"]["closed_trades"], 0)

    def test_negative_basis_no_funding_request(self):
        self.delta = -0.1
        r = self.step("WAIT")
        self.assertLess(r["top"][0]["basis_bps"], 0)
        self.assertNotIn("funding", [c.args[0] for c in self.api.call_args_list])

    def test_invalid_frame_never_writes_history(self):
        self.step("SIGNAL_OPEN")
        f = self.session.feed
        history = list(f.history["ABC"])
        self.now += 20_000
        self.delta = -500
        with self.assertRaises(DataError):
            f.snapshot()
        self.assertEqual(history, list(f.history["ABC"]))

    def test_simulated_70_minute_clock_including_departed_symbol(self):
        self.delta = -0.1
        # 跳转受控时钟，不产生真实等待时间。单价恒定，观望不计方向命中。
        self.enterContext(patch("pulse.clock_ms", side_effect=lambda: self.now))
        for i in range(421):
            rec = self.step("WAIT")
            if i == 30:
                self.assertEqual(len(rec["forecast"]["issued"]), 3)
                self.volume = "1"
        stats = rec["forecast"]["stats"]
        self.assertEqual((stats["scored"], stats["watched"], stats["pending"]), (0, 3, 0))
        self.assertEqual(rec["account"]["closed_trades"], 0)

    def test_network_denied_writes_incomplete_session(self):
        self.api.side_effect = DataError("HTTP 403")
        args = argparse.Namespace(cycles=1, interval=10, spot_fee=10, perp_fee=5, slip=2, buffer=5)
        with TemporaryDirectory() as temp, contextlib.chdir(temp), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(observe(args), 2)
            lines = next(Path("runs").glob("*.jsonl")).read_text(encoding="utf8").splitlines()
            items = [json.loads(line) for line in lines]
            self.assertEqual([r["type"] for r in items], ["start", "error", "end"])
            self.assertFalse(items[-1]["complete"])


if __name__ == "__main__":
    unittest.main()

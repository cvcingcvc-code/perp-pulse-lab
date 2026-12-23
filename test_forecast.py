import json
import unittest

from forecast import Forecast


def tick(t, move=0.5, price=100.0, symbol="BTC"):
    return dict(symbol=symbol, ts_ms=t, last=price, change_5m=move)


class TestForecast(unittest.TestCase):
    def setUp(self):
        self.model = Forecast()

    def send(self, t, *rows):
        prices = {r["symbol"]: (r["ts_ms"], r["last"]) for r in rows}
        return self.model.update(t, list(rows), prices)

    def test_boundaries_and_independent_nonoverlapping_windows(self):
        first = self.send(0, tick(0), tick(0, -0.5, symbol="ETH"))
        self.assertEqual([s["direction"] for s in first["issued"]], ["UP"]*3 + ["DOWN"]*3)
        self.assertFalse(self.send(60_000, tick(60_000, -1))["issued"])
        frame = self.send(300_000, tick(300_000, -1, 103), tick(300_000, 0, 98, "ETH"))
        self.assertEqual([s["horizon_min"] for s in frame["issued"]], [5, 5])
        self.assertEqual((frame["stats"]["scored"], frame["stats"]["hits"]), (2, 2))
        self.assertEqual(frame["stats"]["pending"], 6)
        self.assertAlmostEqual(frame["resolved"][0]["return_pct"], 3)
        self.assertEqual(first["stats"]["by_horizon"]["5"]["scored"], 0)
        self.assertEqual(json.loads(json.dumps(frame, allow_nan=False)), frame)

    def test_warmup_and_watch(self):
        self.assertFalse(self.send(0, tick(0, None))["issued"])
        signal = self.send(1000, tick(1000, -0.499))
        self.assertEqual(signal["issued"][0]["direction"], "WATCH")
        frame = self.model.update(301_000, [], {"BTC": (301_000, 105)})
        self.assertEqual(frame["stats"]["watched"], 1)
        self.assertEqual(frame["stats"]["scored"], 0)
        self.assertIsNone(frame["resolved"][0]["hit"])

    def test_first_valid_quote_after_exit_from_top_ten(self):
        self.send(1000, tick(500, 1))
        self.assertFalse(self.model.update(301_000, [], {"BTC": (300_999, 101)})["resolved"])
        frame = self.model.update(303_000, [], {"BTC": (302_000, 99)})
        self.assertFalse(frame["resolved"][0]["hit"])
        self.assertEqual(frame["resolved"][0]["end_ms"], 302_000)
        self.assertFalse(self.model.update(304_000, [], {"BTC": (304_000, 200)})["resolved"])
        self.assertEqual(self.model.update(901_000, [], {"BTC": (901_000, 101)})["stats"]["hits"], 1)
        frame = self.model.update(3_601_000, [], {"BTC": (3_601_000, 100)})
        self.assertFalse(frame["resolved"][0]["hit"])  # 方向预测遇平盘记未命中
        self.assertEqual(frame["stats"]["pending"], 0)

    def test_expiry_missing_or_delayed(self):
        self.send(0, tick(0))
        self.assertFalse(self.model.update(300_000, [], {})["resolved"])
        frame = self.model.update(375_001, [], {"BTC": (375_000, 110)})
        self.assertEqual(frame["resolved"][0]["status"], "UNSCORED")
        self.assertIsNone(frame["resolved"][0]["return_pct"])
        frame = self.model.update(975_000, [], {"BTC": (975_000, 101)})
        self.assertEqual(frame["stats"]["hits"], 1)
        frame = self.model.update(3_675_001, [], {})
        self.assertEqual(frame["stats"]["unscored"], 2)
        self.assertEqual(frame["stats"]["scored"], 1)

    def test_future_duplicate_and_disordered(self):
        self.assertFalse(self.send(0, tick(10))["issued"])
        self.send(100, tick(100, None))
        self.assertFalse(self.send(101, tick(99))["issued"])
        self.assertFalse(self.send(102, tick(100))["issued"])
        self.send(200, tick(200))
        self.assertFalse(self.model.update(300_200, [], {"BTC": (300_201, 104)})["resolved"])
        self.assertFalse(self.send(300_000, tick(300_000))["issued"])
        frame = self.model.update(300_300, [], {"BTC": (300_300, 97)})
        self.assertEqual((frame["stats"]["scored"], frame["stats"]["hits"]), (1, 0))


if __name__ == "__main__":
    unittest.main()

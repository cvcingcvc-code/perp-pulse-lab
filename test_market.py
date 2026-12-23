"""Offline checks for the saved market sample and OKX response handling."""

import json
import unittest
from unittest.mock import patch

import market as m
from market import DataError

T = 1_798_039_833_826


def instrument(coin="BTC", kind="SWAP", **extra):
    swap = kind == "SWAP"
    row = dict(instId=coin + ("-USDT-SWAP" if swap else "-USDT"),
               instType=kind, state="live", instCategory="1", ruleType="normal")
    if swap:
        row.update(ctValCcy=coin, ctVal="0.01", ctMult="1", ctType="linear", settleCcy="USDT")
    else:
        row.update(baseCcy=coin, quoteCcy="USDT")
    return {**row, **extra}


def tick(coin="BTC", kind="SWAP", now=T, **extra):
    row = dict(instId=instrument(coin, kind)["instId"], instType=kind, ts=str(now),
               last="100", open24h="80", volCcy24h="125000", vol24h="12500000",
               bidPx="99.99", askPx="100.01", bidSz="200", askSz="130")
    return {**row, **extra}


class MarketTests(unittest.TestCase):
    def test_saved_sample(self):
        rows = m.sample_rows()
        self.assertEqual(len(rows), 44)
        self.assertEqual([r["symbol"] for r in rows[:5]], ["ZEC", "STRK", "HOME", "INIT", "BTW"])
        self.assertEqual(max(rows, key=lambda x: x["change_pct"])["symbol"], "HOME")
        self.assertEqual(min(rows, key=lambda x: x["change_pct"])["symbol"], "O")
        self.assertAlmostEqual(rows[0]["basis_bps"], (689.35 / 689.67 - 1) * 1e4)
        self.assertIsNone(rows[2]["basis_bps"])
        self.assertTrue(all(r["change_5m"] is None for r in rows))
        json.dumps(rows, allow_nan=False)

    def test_classification_and_mapping(self):
        swaps = [instrument(), instrument("X", state="suspend"),
                 instrument("Y", instCategory="2"), instrument("Z", ruleType="pre_market"),
                 instrument("A", ctType="inverse"), instrument("B", settleCcy="USD"),
                 instrument("C", instId="C-USDC-SWAP"), instrument("Q", kind="SPOT")]
        self.assertEqual(list(m.index_by_coin(swaps, "SWAP", meta=True)), ["BTC"])
        spots = [instrument(kind="SPOT"), instrument("A", "SPOT", baseCcy="B"),
                 instrument("C", "SPOT", quoteCcy="USD")]
        self.assertEqual(list(m.index_by_coin(spots, "SPOT", meta=True)), ["BTC"])
        for invalid in ([tick(), tick()], [tick(kind="SPOT")], []):
            with self.assertRaises(DataError):
                m.index_by_coin(invalid, "SWAP")

    def test_turnover_is_estimated_from_base_volume_not_contracts(self):
        row = m.market_row("BTC", tick())
        self.assertEqual(row["turnover"], 12_500_000)
        self.assertEqual(row["change_pct"], 25)
        self.assertAlmostEqual(row["spread_bps"], 2)

    def test_rank_over_eligible_universe_before_limit(self):
        def row(name, volume, move, spread=5):
            return dict(symbol=name, turnover=volume, change_pct=move, spread_bps=spread)

        pool = [row("B", m.FLOOR, -60, 20), row("A", m.FLOOR, 60),
                row("C", 2 * m.FLOOR, 20), row("D", 3 * m.FLOOR, 1),
                row("THIN", m.FLOOR - 1, 1000), row("WIDE", 1e12, 2000, 20.1)]
        ranked = m.rank(pool)
        self.assertEqual([r["symbol"] for r in ranked], ["D", "C", "A", "B"])
        self.assertEqual([r["score"] for r in ranked], [60, 160 / 3, 80 / 3, 80 / 3])
        self.assertNotIn("score", pool[0])
        self.assertEqual(m.rank([pool[0]])[0]["score"], 0)
        self.assertEqual(m.rank([]), [])

    def test_bad_fields(self):
        for value in (True, None, "NaN", "inf", "-1", "0", "1e-100", "1e80"):
            with self.subTest(value=value), self.assertRaises(DataError):
                m.market_row("BTC", tick(last=value))
        for value in ("", None, T / 1000, -T, "1798039833"):
            with self.assertRaises(DataError):
                m.timestamp(value)
        with self.assertRaises(DataError):
            m.market_row("BTC", tick(bidPx="102"))

    def test_contract_sizes_and_skew(self):
        pair = m.match_pair("BTC", instrument(), tick(), tick(kind="SPOT", now=T - 1200),
                            T, T + 999_000)
        self.assertEqual((pair.spot_bid_qty, pair.spot_ask_qty), (200, 130))
        self.assertEqual((pair.perp_bid_qty, pair.perp_ask_qty), (2, 1.3))
        self.assertEqual((pair.ts_ms, pair.next_funding_ms), (T, T + 999_000))
        for contract in (None, instrument(ctValCcy="USDT"), instrument(ctVal="0"),
                         instrument(ctMult="2"), instrument(instId="ETH-USDT-SWAP")):
            with self.assertRaises(DataError):
                m.match_pair("BTC", contract, tick(), tick(kind="SPOT"), T, 0)
        for spot in (None, tick("ETH", "SPOT"), tick(kind="SPOT", now=T - 1501),
                     tick(kind="SPOT", now=T + 1001), tick(kind="SPOT", askSz="0"),
                     tick(kind="SPOT", bidPx="101")):
            with self.assertRaises(DataError):
                m.match_pair("BTC", instrument(), tick(), spot, T, 0)
        with self.assertRaises(DataError):
            m.match_pair("BTC", instrument(), tick(), tick(kind="SPOT"), T + 5001, 0)


class ReadOnlyTests(unittest.TestCase):
    @patch("market.request.build_opener")
    def test_only_three_public_get_paths(self, builder):
        for kind, arg in (("trade/order", "SWAP"), ("tickers", "FUTURES"),
                          ("funding", "BTC-USDT-SWAP&foo"), ("funding", "../BTC-USDT-SWAP"),
                          ("funding", "BTC-USDT-SWAP\n"), ("instruments", "SPOT/../trade")):
            with self.assertRaises(DataError):
                m.get_data(kind, arg)
        builder.assert_not_called()
        with self.assertRaises(DataError):
            m.NoRedirect().redirect_request()
        opener = builder.return_value
        opener.open.return_value.__enter__.return_value.read.return_value = b'{"code":"0","data":[{}]}'
        for kind, arg, suffix in (("instruments", "SPOT", "public/instruments?instType=SPOT"),
                                  ("tickers", "SWAP", "market/tickers?instType=SWAP"),
                                  ("funding", "BTC-USDT-SWAP", "public/funding-rate?instId=BTC-USDT-SWAP")):
            self.assertEqual(m.get_data(kind, arg), [{}])
            req = opener.open.call_args.args[0]
            self.assertEqual(req.get_method(), "GET")
            self.assertEqual(req.full_url, "https://www.okx.com/api/v5/" + suffix)
            self.assertIsNone(req.data)
            self.assertFalse(req.has_header("Authorization"))

    @patch("market.request.build_opener")
    def test_reject_errors_and_invalid_responses(self, builder):
        opener = builder.return_value
        reader = opener.open.return_value.__enter__.return_value.read
        for body in (b"{}", b"<html>", b'{"code":"1","data":[{}]}',
                     b'{"code":"0","data":[]}', b'{"code":"0","data":[0]}'):
            reader.return_value = body
            with self.assertRaises(DataError):
                m.get_data("tickers", "SWAP")
        with patch.object(m, "MAX_BYTES", 3):
            reader.return_value = b'{"code":"0","data":[{}]}'
            with self.assertRaises(DataError):
                m.get_data("tickers", "SWAP")
        opener.open.side_effect = TimeoutError("offline")
        with self.assertRaises(DataError):
            m.get_data("tickers", "SWAP")


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.now = T
        self.feed = m.Feed()
        self.coins = ["BTC"]
        self.tickers = {}
        self.funding_data = [dict(instId="BTC-USDT-SWAP", ts=str(T), fundingTime=str(T + 500_000))]
        self.enterContext(patch("market.clock_ms", side_effect=lambda: self.now))
        self.api = self.enterContext(patch("market.get_data", side_effect=self.response))

    def response(self, kind, value):
        if kind == "instruments":
            return [instrument(c, value) for c in self.coins]
        if kind == "funding":
            return self.funding_data
        if kind == "tickers":
            return [tick(c, value, self.now, **self.tickers.get(c, {})) for c in self.coins]
        raise AssertionError(kind)

    def test_window_and_reset(self):
        for seconds in range(0, 301, 60):
            self.now = T + seconds * 1000
            self.tickers = {"BTC": {"last": str(100 + seconds / 10)}}
            rows, count = self.feed.snapshot()
            self.assertEqual(count, 1)
            if seconds < 300:
                self.assertIsNone(rows[0]["change_5m"])
            else:
                self.assertAlmostEqual(rows[0]["change_5m"], 30)
        meta_calls = [x for x in self.api.call_args_list if x.args[0] == "instruments"]
        self.assertEqual(len(meta_calls), 4)
        self.now += 90_001
        self.assertIsNone(self.feed.snapshot()[0][0]["change_5m"])
        for dt in (0, -1000):
            self.now += dt
            with self.assertRaises(DataError):
                self.feed.snapshot()

    def test_coverage_is_measured_before_liquidity_filter(self):
        self.coins = ["BTC", "ETH", "SOL", "XRP", "ZEC"]
        self.tickers = {"ETH": {"ts": str(T - 6000)}, "SOL": {"volCcy24h": "10"}}
        rows, count = self.feed.snapshot()
        self.assertEqual((len(rows), count), (3, 4))
        self.assertEqual(self.feed.pair("BTC").perp_bid_qty, 2)
        with self.assertRaises(DataError):
            self.feed.pair("NOPE")
        self.now += 10_000
        self.tickers["BTC"] = {"open24h": "NaN"}
        with self.assertRaises(DataError):
            self.feed.snapshot()

    def test_funding_matching_and_clock(self):
        self.assertEqual(self.feed.funding("BTC"), T + 500_000)
        initial = self.funding_data[0]
        for bad in ([], [initial, initial], [dict(initial, instId="X-USDT-SWAP")],
                    [dict(initial, ts=str(T - 120_001))], [dict(initial, fundingTime=str(T))]):
            self.funding_data = bad
            with self.assertRaises(DataError):
                self.feed.funding("BTC")


if __name__ == "__main__":
    unittest.main()

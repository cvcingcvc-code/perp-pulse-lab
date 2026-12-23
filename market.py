"""OKX 公开只读 REST 数据源、热度排序、盘口校验。无交易客户端。"""

from bisect import bisect_left
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import math
from pathlib import Path
import re
from time import time
from urllib import request, parse, error

from paper import Pair

PUBLIC = {
    "instruments": "public/instruments",
    "tickers": "market/tickers",
    "funding": "public/funding-rate",
}
MAX_BYTES = 12_000_000
MAX_AGE = 5_000
MAX_SKEW = 1_500
FLOOR = 10_000_000
MAX_SPREAD = 20
SAMPLE = Path(__file__).parent / "samples" / "okx_20261223_233033.csv"


class DataError(ValueError):
    pass


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise DataError("拒绝转向未核验地址")


def get_data(kind, value):
    if kind not in PUBLIC:
        raise DataError("仅允许指定公开行情路径")
    if kind == "funding":
        if not re.fullmatch(r"[A-Z0-9]{1,32}-USDT-SWAP", value):
            raise DataError("合约标识无效")
        params = {"instId": value}
    else:
        if value not in ("SWAP", "SPOT"):
            raise DataError("市场类型无效")
        params = {"instType": value}
    url = "https://www.okx.com/api/v5/" + PUBLIC[kind] + "?" + parse.urlencode(params)
    try:
        req = request.Request(url, method="GET", headers={"Accept": "application/json"})
        with request.build_opener(NoRedirect()).open(req, timeout=6) as resp:
            body = resp.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise DataError("响应体过大")
        payload = json.loads(body)
    except error.HTTPError as exc:
        raise DataError(f"{kind} HTTP {exc.code}，停止本次采样") from exc
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise DataError(f"{kind} 无法获取有效行情 ({type(exc).__name__})") from exc
    if not isinstance(payload, dict) or payload.get("code") != "0":
        raise DataError(f"{kind} 服务未返回成功状态")
    data = payload.get("data")
    if not isinstance(data, list) or not data or not all(isinstance(x, dict) for x in data):
        raise DataError(f"{kind} 返回空列表或格式不符")
    return data


def clock_ms():
    return int(time() * 1000)


def num(value):
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise DataError("缺少有效数值") from exc
    if isinstance(value, bool) or not math.isfinite(n) or not 1e-20 <= n <= 1e21:
        raise DataError("数值非正或超出范围")
    return n


def timestamp(value):
    if not re.fullmatch(r"[0-9]{13}", str(value)):
        raise DataError("时间戳无效")
    return int(value)


def fresh(ts, now, age=MAX_AGE):
    if not -1000 <= now - ts <= age:
        raise DataError("行情过期或时钟偏差")


def index_by_coin(data, market, *, meta=False):
    pattern = r"([A-Z0-9]{1,32})-USDT" + ("-SWAP" if market == "SWAP" else "")
    result = {}
    for item in data:
        match = re.fullmatch(pattern, str(item.get("instId", "")))
        if not match or item.get("instType") != market:
            continue
        coin = match[1]
        if meta:
            if item.get("state") != "live" or item.get("instCategory") != "1":
                continue
            if item.get("ruleType") != "normal":
                continue
            if market == "SWAP":
                if item.get("settleCcy") != "USDT" or item.get("ctType") != "linear":
                    continue
            elif item.get("baseCcy") != coin or item.get("quoteCcy") != "USDT":
                continue
        if coin in result:
            raise DataError("重复合约或币种")
        result[coin] = item
    if not result:
        raise DataError(f"{market} 无合格数据，检查接口与资产分类")
    return result


def market_row(coin, ticker):
    last, opening, volume, bid, ask = (num(ticker.get(k)) for k in
                                       ("last", "open24h", "volCcy24h", "bidPx", "askPx"))
    if ask < bid:
        raise DataError("盘口交叉")
    return dict(symbol=coin, last=last, change_pct=(last / opening - 1) * 100,
                turnover=last * volume, spread_bps=20_000 * (ask - bid) / (ask + bid),
                ts_ms=timestamp(ticker.get("ts")), basis_bps=None, change_5m=None)


def rank(rows):
    """入选样本中严格小于当前值的占比，0 到 100。同分按估算额和币名排序。"""
    eligible = [r.copy() for r in rows if r["turnover"] >= FLOOR and r["spread_bps"] <= MAX_SPREAD]
    sizes = sorted(r["turnover"] for r in eligible)
    moves = sorted(abs(r["change_pct"]) for r in eligible)
    denom = max(1, len(eligible) - 1)
    for r in eligible:
        r["score"] = (60 * bisect_left(sizes, r["turnover"]) +
                      40 * bisect_left(moves, abs(r["change_pct"]))) / denom
    return sorted(eligible, key=lambda r: (-r["score"], -r["turnover"], r["symbol"]))


def sample_rows():
    with SAMPLE.open(encoding="utf8", newline="") as f:
        result = []
        for row in csv.DictReader(f):
            data = market_row(row["symbol"], {**row, "ts": row["ts_ms"]})
            if row["spot_ask"]:
                if abs(timestamp(row["spot_ts_ms"]) - data["ts_ms"]) > MAX_SKEW:
                    raise DataError("历史样本双腿不同步")
                data["basis_bps"] = (num(row["bidPx"]) / num(row["spot_ask"]) - 1) * 1e4
            result.append(data)
        return rank(result)


def match_pair(symbol, contract, swap, spot, now, funding_ms):
    if not contract or contract.get("ctValCcy") != symbol or num(contract.get("ctMult")) != 1:
        raise DataError("面值币种或乘数不支持")
    unit = num(contract.get("ctVal"))
    if not swap or not spot:
        raise DataError("缺少永续或现货")
    if (swap.get("instId") != symbol + "-USDT-SWAP" or
            contract.get("instId") != swap["instId"] or spot.get("instId") != symbol + "-USDT"):
        raise DataError("两腿币种不一致")
    a, b = timestamp(swap.get("ts")), timestamp(spot.get("ts"))
    for ts in (a, b):
        fresh(ts, now)
    if abs(a - b) > MAX_SKEW:
        raise DataError("两腿报价不同步")
    sb, sa, sqb, sqa = (num(spot.get(k)) for k in ("bidPx", "askPx", "bidSz", "askSz"))
    pb, pa, pqb, pqa = (num(swap.get(k)) for k in ("bidPx", "askPx", "bidSz", "askSz"))
    if sa < sb or pa < pb:
        raise DataError("盘口交叉")
    return Pair(symbol, max(a, b), sb, sa, sqb, sqa, pb, pa, unit * pqb, unit * pqa, funding_ms)


class Feed:
    def __init__(self):
        self.meta_ms = 0
        self.history = {}
        self.meta = {}
        self.ticks = {}
        self.last_event = 0
        self.latest_prices = {}

    def _both(self, kind):
        with ThreadPoolExecutor(max_workers=2) as executor:
            tasks = {m: executor.submit(get_data, kind, m) for m in ("SWAP", "SPOT")}
            return {m: index_by_coin(f.result(), m, meta=kind == "instruments")
                    for m, f in tasks.items()}

    def snapshot(self):
        if clock_ms() - self.meta_ms >= 300_000 or not self.meta:
            self.meta = self._both("instruments")
            self.meta_ms = clock_ms()
        self.ticks = self._both("tickers")
        now = clock_ms()
        rows = []
        for coin in self.meta["SWAP"]:
            try:
                r = market_row(coin, self.ticks["SWAP"].get(coin, {}))
                ts = r["ts_ms"]
                fresh(ts, now)
            except DataError:
                continue
            history = self.history.get(coin)
            if history and ts <= history[-1][0]:
                continue
            rows.append(r)
        if len(rows) < 0.8 * len(self.meta["SWAP"]):
            raise DataError("有效永续行情覆盖不足 80%，整轮停止")
        for r in rows:
            coin, ts = r["symbol"], r["ts_ms"]
            history = self.history.setdefault(coin, deque(maxlen=180))
            if history and ts - history[-1][0] > 90_000:
                history.clear()
            while history and history[0][0] < ts - 330_000:
                history.popleft()
            if history and ts - history[0][0] >= 300_000:
                base = min((x for x in history if ts - x[0] >= 300_000),
                           key=lambda x: ts - x[0])
                r["change_5m"] = (r["last"] / base[1] - 1) * 100
            history.append((ts, r["last"]))
        self.last_event = max(r["ts_ms"] for r in rows)
        self.latest_prices = {r["symbol"]: (r["ts_ms"], r["last"]) for r in rows}
        return rank(rows), len(rows)

    def pair(self, coin, funding_ms=0):
        if coin not in self.meta["SPOT"]:
            raise DataError("无符合条件的同名现货")
        return match_pair(coin, self.meta["SWAP"].get(coin), self.ticks["SWAP"].get(coin),
                          self.ticks["SPOT"].get(coin), clock_ms(), funding_ms)

    def funding(self, coin):
        code = coin + "-USDT-SWAP"
        data = get_data("funding", code)
        if len(data) != 1 or data[0].get("instId") != code:
            raise DataError("结算信息不匹配")
        now = clock_ms()
        fresh(timestamp(data[0].get("ts")), now, 120_000)
        when = timestamp(data[0].get("fundingTime"))
        if when <= now:
            raise DataError("结算时间已过")
        return when

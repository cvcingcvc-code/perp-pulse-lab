"""只研究买现货、卖同单位 USDT 线性永续。无网络、账号、订单或资金接口。

同一时刻的两个最优档视为可同时成交，成交量不足则整对不成交。
该近似忽略排队、部分成交、交易规格、借贷、保证金与强平，盈亏只作研究。
"""

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class Pair:
    symbol: str
    ts_ms: int
    spot_bid: float
    spot_ask: float
    spot_bid_qty: float
    spot_ask_qty: float
    perp_bid: float
    perp_ask: float
    perp_bid_qty: float
    perp_ask_qty: float
    next_funding_ms: int


def _timestamp(value):
    return type(value) is int and 0 < value < 10**15


def _valid_book(p):
    values = (p.spot_bid, p.spot_ask, p.perp_bid, p.perp_ask,
              p.spot_bid_qty, p.spot_ask_qty, p.perp_bid_qty, p.perp_ask_qty)
    return (all(type(v) in (float, int) and 1e-20 <= v <= 1e20 and isfinite(v)
                for v in values)
            and p.spot_bid <= p.spot_ask and p.perp_bid <= p.perp_ask)


def _event(action, reason, **data):
    return dict(action=action, reason=reason, **data)


class Engine:
    """单进程内的纸面账户。输入须已核对标的、单位、时间戳及报价新鲜度。"""

    BUDGET = 10_000.0
    LEG_CAP = 100.0
    SIGNAL_TTL_MS = 90_000
    MAX_HOLD_MS = 900_000
    FUNDING_GUARD_MS = 120_000
    CLOSE_BPS = 5.0
    LOSS_BPS = 100.0

    def __init__(self, *, spot_fee_bps=10, perp_fee_bps=5, slippage_bps=2, buffer_bps=5):
        params = (spot_fee_bps, perp_fee_bps, slippage_bps, buffer_bps)
        if not all(type(v) in (int, float) and 0 <= v <= 1000 for v in params):
            raise ValueError("费率、滑点和缓冲应为 0 至 1000 之间的有限基点数")
        self.spot_fee = spot_fee_bps / 10_000
        self.perp_fee = perp_fee_bps / 10_000
        self.slip = slippage_bps / 10_000
        self.buffer_bps = buffer_bps
        self._last = {}
        self._signal = None
        self._entry = None
        self._qty = 0.0
        self._deadline = None
        self._close_reason = None
        self._halt = None
        self._mark = None
        self._mark_ts = None
        self._trades = 0
        self._totals = dict(gross=0.0, fees=0.0, slippage=0.0, net=0.0)

    @property
    def tracked_symbol(self):
        pair = self._entry or self._signal
        return pair.symbol if pair else None

    def _pnl(self, entry, qty, sell_spot, buy_perp):
        # 使用各腿真实方向的买卖一档，点差已体现在价格中，不再重复扣。
        gross = qty * ((sell_spot - entry.spot_ask) + (entry.perp_bid - buy_perp))
        slippage = qty * self.slip * (entry.spot_ask + entry.perp_bid + sell_spot + buy_perp)
        spot_value = qty * (entry.spot_ask * (1 + self.slip) + sell_spot * (1 - self.slip))
        perp_value = qty * (entry.perp_bid * (1 - self.slip) + buy_perp * (1 + self.slip))
        fees = spot_value * self.spot_fee + perp_value * self.perp_fee
        return dict(gross=gross, fees=fees, slippage=slippage, net=gross - fees - slippage)

    def _size(self, p):
        # 两边等标的数量，仅允许成交时缩小预定数量，禁止加码。
        return self.LEG_CAP / max(p.spot_ask * (1 + self.slip), p.perp_bid)

    def _consider(self, p):
        signal = self._signal
        self._signal = None
        failure = "CANCEL" if signal else "WAIT"
        reserve = self.LEG_CAP * (2 + self.spot_fee + self.perp_fee)
        if self.BUDGET + self._totals["net"] < reserve:
            return _event(failure, "模拟账户可用资金不足，停止新开仓")
        if signal and p.ts_ms - signal.ts_ms > self.SIGNAL_TTL_MS:
            return _event(failure, "信号超时，丢弃本次机会")
        if not _timestamp(p.next_funding_ms):
            return _event(failure, "缺少有效的下次资金费时间")
        if signal and signal.next_funding_ms != p.next_funding_ms:
            return _event(failure, "资金费时点变化，原信号失效")
        if p.next_funding_ms - p.ts_ms <= self.FUNDING_GUARD_MS + self.SIGNAL_TTL_MS:
            return _event(failure, "接近资金费结算，禁止开仓")

        # 假设未来两边中价相同，现货价格与各自点差不变。仅为情景估算。
        exit_perp = (p.spot_bid + p.spot_ask + p.perp_ask - p.perp_bid) / 2
        qty = min(self._size(signal or p), self._size(p))
        scenario = self._pnl(p, qty, p.spot_bid, exit_perp)
        margin = scenario["net"] / (qty * p.spot_ask) * 10_000
        info = dict(entry_spread_bps=(p.perp_bid / p.spot_ask - 1) * 10_000,
                    convergence_net_bps=margin)
        if margin <= self.buffer_bps:
            return _event(failure, "假设中价收敛，扣除四次费用和滑点后余量不足", **info)
        if min(p.spot_ask_qty, p.perp_bid_qty) < qty:
            return _event(failure, "现货卖一或永续买一数量不足", **info)
        if not signal:
            self._signal = p
            return _event("SIGNAL_OPEN", "发现正基差，等待下一帧复核", qty=qty, **info)

        self._entry, self._qty = p, qty
        self._deadline = p.next_funding_ms
        self._update_mark(p)
        return _event("OPEN", "模拟买入现货、卖出等量永续", qty=qty,
                      spot_fill=p.spot_ask * (1 + self.slip),
                      perp_fill=p.perp_bid * (1 - self.slip), **info)

    def _update_mark(self, p):
        self._mark_ts = p.ts_ms
        self._mark = None
        if min(p.spot_bid_qty, p.perp_ask_qty) >= self._qty:
            self._mark = self._pnl(self._entry, self._qty, p.spot_bid, p.perp_ask)

    def _manage(self, p):
        self._update_mark(p)
        if self._close_reason:
            if self._mark is None:
                return _event("HOLD", "等待模拟平仓，反向一档数量不足")
            pnl = self._mark
            for k, value in pnl.items():
                self._totals[k] += value
            self._trades += 1
            event = _event("CLOSE", "已模拟平仓，" + self._close_reason, qty=self._qty,
                           spot_fill=p.spot_bid * (1 - self.slip),
                           perp_fill=p.perp_ask * (1 + self.slip), **pnl)
            self._entry = self._deadline = self._close_reason = self._mark = self._mark_ts = None
            self._qty = 0.0
            return event

        exit_bps = (p.perp_ask / p.spot_bid - 1) * 10_000
        if not _timestamp(p.next_funding_ms):
            reason = "资金费时间缺失"
        elif self._deadline - p.ts_ms <= self.FUNDING_GUARD_MS:
            reason = "临近资金费结算"
        elif p.ts_ms - self._entry.ts_ms >= self.MAX_HOLD_MS:
            reason = "持仓超时"
        elif self._mark is None:
            reason = "可退出数量不足，优先退出"
        elif self._mark["net"] <= -(self._qty * self._entry.spot_ask) * self.LOSS_BPS / 10_000:
            reason = "估算净损失达到止损阈值"
        elif exit_bps <= self.CLOSE_BPS:
            reason = "回补价差已收敛"
        else:
            return _event("HOLD", "未达到退出条件", exit_spread_bps=exit_bps)
        self._close_reason = reason
        return _event("SIGNAL_CLOSE", reason + "，等待下一帧退出", exit_spread_bps=exit_bps)

    def interrupt(self, reason):
        """快照故障时不沿用旧估值。持仓保留，下一帧先管理风险。"""
        if self._halt:
            return _event("HALT", self._halt)
        if self._entry:
            self._mark = self._mark_ts = None
            self._close_reason = self._close_reason or "报价不连续，恢复后优先退出"
            return _event("FREEZE", reason)
        if self._signal:
            self._signal = None
            return _event("CANCEL", reason)
        return _event("SKIP", reason)

    def step(self, pair: Pair) -> dict:
        p = pair
        if self._halt:
            return _event("HALT", self._halt)
        if not isinstance(p.symbol, str) or not p.symbol.strip() or not _timestamp(p.ts_ms):
            return _event("SKIP", "标的或时间戳无效")
        if self.tracked_symbol and p.symbol != self.tracked_symbol:
            return _event("SKIP", "已有其他标的待处理")
        if p.ts_ms <= self._last.get(p.symbol, 0):
            return _event("SKIP", "重复或乱序快照")
        self._last[p.symbol] = p.ts_ms

        if self._entry:
            if _timestamp(p.next_funding_ms):
                self._deadline = min(self._deadline, p.next_funding_ms)
            if p.ts_ms >= self._deadline:
                self._halt = "持仓跨过资金费时点，资金费未知，暂停并保留未核算仓位"
                self._mark = self._mark_ts = None
                return _event("HALT", self._halt)

        if not _valid_book(p):
            self._mark = self._mark_ts = None
            if self._signal:
                self._signal = None
                return _event("CANCEL", "复核报价无效，撤销候选")
            return _event("SKIP", "盘口无效，未模拟成交")
        return self._manage(p) if self._entry else self._consider(p)

    def summary(self) -> dict:
        if self._halt:
            state, status = "HALTED", self._halt
        elif self._close_reason:
            state, status = "PENDING_CLOSE", "待模拟平仓，" + self._close_reason
        elif self._entry:
            state, status = "OPEN", "模拟持仓中"
        elif self._signal:
            state, status = "PENDING_OPEN", "待复核开仓"
        else:
            state, status = "FLAT", "空仓"
        unrealized = self._mark["net"] if self._mark else (None if self._entry else 0.0)
        net = self._totals["net"]
        return dict(state=state, status=status, symbol=self.tracked_symbol,
                    initial_budget=self.BUDGET, closed_trades=self._trades,
                    gross=self._totals["gross"], fees=self._totals["fees"],
                    slippage=self._totals["slippage"], realized_net=net,
                    open_net_estimate=unrealized, mark_as_of_ms=self._mark_ts,
                    equity_estimate=None if unrealized is None else self.BUDGET + net + unrealized,
                    model="纸面 USDT，等量双腿一档同时成交，忽略交易规格与保证金。"
                          "费用、滑点仅统计已平仓，未平仓按最后有效反向报价估算净值，不跨资金费。")

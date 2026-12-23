"""热门币方向基线。只记录预测和事后验证，不向模拟账户发单。"""

from math import isfinite

HORIZONS = (5, 15, 60)
GRACE_MS = 75_000


class Forecast:
    """按观察时刻起算，单币同周期始终只保留一条待验证判断。"""

    def __init__(self):
        self.pending = {}
        self.last_ms = -1
        self.last_quote = {}
        self.counts = {h: dict(scored=0, hits=0, watched=0, unscored=0) for h in HORIZONS}

    def _stats(self):
        totals = {key: sum(c[key] for c in self.counts.values()) for key in self.counts[5]}
        return dict(**totals, pending=len(self.pending),
                    by_horizon={str(h): c.copy() for h, c in self.counts.items()})

    def update(self, now_ms: int, top: list[dict],
               prices: dict[str, tuple[int, float]]) -> dict:
        """prices 应是本帧已校验的新鲜合约行情，含离榜币。时间均为毫秒。"""
        issued, resolved = [], []
        if now_ms <= self.last_ms:
            return dict(issued=issued, resolved=resolved, stats=self._stats())
        self.last_ms = now_ms

        valid = {}
        for symbol, (ts, price) in prices.items():
            if (self.last_quote.get(symbol, -1) < ts <= now_ms and
                    0 < price and isfinite(price)):
                valid[symbol] = (ts, price)
                self.last_quote[symbol] = ts

        # 必须先验证旧判断，再用当前帧发出新判断。只接收截止时刻之后的报价。
        for key, signal in list(self.pending.items()):
            symbol, horizon = key
            due = signal["due_ms"]
            if now_ms < due:
                continue
            ts, price = valid.get(symbol, (None, None))
            counts = self.counts[horizon]
            change = hit = None
            if now_ms > due + GRACE_MS:
                status = "UNSCORED"
                ts = price = None
                counts["unscored"] += 1
            elif ts is None or ts < due:
                continue
            else:
                change = (price / signal["start_price"] - 1) * 100
                direction = signal["direction"]
                if direction == "WATCH":
                    status = "WATCH"
                    counts["watched"] += 1
                else:
                    status = "SCORED"
                    hit = change > 0 if direction == "UP" else change < 0
                    counts["scored"] += 1
                    counts["hits"] += int(hit)
            resolved.append(dict(signal, status=status, end_ms=ts, end_price=price,
                                 return_pct=change, hit=hit, resolved_ms=now_ms))
            del self.pending[key]

        for row in top[:10]:
            symbol, move = row["symbol"], row["change_5m"]
            if move is None or not isfinite(move):
                continue  # 预热不占用预测周期
            if valid.get(symbol) != (row["ts_ms"], row["last"]):
                continue
            direction = "UP" if move >= 0.5 else "DOWN" if move <= -0.5 else "WATCH"
            for horizon in HORIZONS:
                key = (symbol, horizon)
                if key in self.pending:
                    continue
                signal = dict(symbol=symbol, horizon_min=horizon, issued_ms=now_ms,
                              due_ms=now_ms + horizon * 60_000, quote_ms=row["ts_ms"],
                              start_price=row["last"], change_5m=move, direction=direction)
                self.pending[key] = signal
                issued.append(signal.copy())
        return dict(issued=issued, resolved=resolved, stats=self._stats())

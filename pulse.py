"""Perp Pulse Lab • Python 3.11+ • 仅公开行情与本地模拟。"""

import argparse
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import time

from market import DataError, Feed, clock_ms, sample_rows
from paper import Engine, Pair
from forecast import Forecast

CN = timezone(timedelta(hours=8))
TOP = 10


def cn(ms):
    return datetime.fromtimestamp(ms / 1000, CN).strftime("%Y-%m-%d %H:%M:%S")


def display(rows):
    print(" #  代码             热度    24h涨跌     约5m涨跌   估算24h额(百万U)    开仓基差(bp)")
    for i, r in enumerate(rows, 1):
        bps = "—" if r["basis_bps"] is None else f"{r['basis_bps']:+.2f}"
        m = "—" if r["change_5m"] is None else f"{r['change_5m']:+.2f}%"
        print(f"{i:>2}  {r['symbol']:<14} {r['score']:>5.1f}  {r['change_pct']:>+8.2f}%"
              f"  {m:>9}    {r['turnover'] / 1e6:>12,.2f}        {bps:>8}")
        if r.get("skip"):
            print("     ↳", r["skip"])


def snapshot():
    rows = sample_rows()
    top = rows[:TOP]
    print("OKX 真实历史快照 · 北京时间", cn(max(r["ts_ms"] for r in rows)), "· 不联网")
    print(f"合格 288，筛后 {len(rows)}，按热度复核前 {len(top)}")
    display(top)
    high, low = max(rows, key=lambda x: x["change_pct"]), min(rows, key=lambda x: x["change_pct"])
    print(f"入围池领涨 {high['symbol']} {high['change_pct']:+.2f}% · "
          f"领跌 {low['symbol']} {low['change_pct']:+.2f}%")
    if all(r["basis_bps"] is None or r["basis_bps"] <= 0 for r in top):
        matched = sum(r["basis_bps"] is not None for r in top)
        print(f"可比较 {matched} 对，正基差 0 对。本次保持空仓。")
    print("只复算筛选和开仓方向。单帧不计算策略收益。")


def demo():
    print("合成测试行情 · 不联网 · 数值仅用于验证代码")
    t = 1_800_000_000_000
    for label, premiums in (("收敛", [0.8, 0.8, 0.01, 0.01]),
                            ("退出报价反转", [0.8, 0.8, 0.01, 1.50]),
                            ("费用吞掉价差", [0.25, 0.25, 0.01, 0.01])):
        e = Engine()
        print("\n情景", label)
        for i, d in enumerate(premiums):
            p = Pair("DEMO", t + i * 10_000, 99.99, 100, 10, 10, 100 + d, 100.01 + d,
                     10, 10, t + 3_600_000)
            result = e.step(p)
            print(f"+{i*10:02}秒 {result['action']:<14} {result['reason']}")
        a = e.summary()
        print("闭合 {closed_trades} 笔 · 毛额 {gross:+.4f} · 费用 {fees:.4f} · "
              "滑点 {slippage:.4f} · 净额 {realized_net:+.4f} 模拟 USDT".format(**a))


class Session:
    """行情与研究账户绑定到一次独立运行，跨进程不开启隐式续仓。"""
    def __init__(self, feed=None, engine=None):
        self.feed = feed or Feed()
        self.engine = engine or Engine()
        self.last_pair_ts = {}
        self.forecast = Forecast()

    def _step(self, sym):
        feed = self.feed
        when = feed.funding(sym)
        p = feed.pair(sym, when)  # 网络等待后再次验证两腿均未过期
        times = tuple(int(feed.ticks[k][sym]["ts"]) for k in ("SWAP", "SPOT"))
        last = self.last_pair_ts.get(sym)
        if last and any(a <= b for a, b in zip(times, last)):
            raise DataError("至少一腿重复或乱序")
        self.last_pair_ts[sym] = times
        return self.engine.step(p), dict(quote=asdict(p), swap_ts=times[0], spot_ts=times[1])

    def tick(self):
        feed, engine = self.feed, self.engine
        eligible, covered = feed.snapshot()
        top = eligible[:TOP]
        record = dict(event_ms=feed.last_event, covered=covered, universe=len(feed.meta["SWAP"]),
                      eligible=len(eligible), top=top)
        record["forecast"] = self.forecast.update(max(clock_ms(), feed.last_event), top,
                                                  feed.latest_prices)
        if eligible:
            record["extremes"] = [
                (item["symbol"], item["change_pct"]) for item in
                (max(eligible, key=lambda x: x["change_pct"]), min(eligible, key=lambda x: x["change_pct"]))
            ]
        usable = []
        for r in top:
            try:
                pair = feed.pair(r["symbol"])
                r["basis_bps"] = (pair.perp_bid / pair.spot_ask - 1) * 10_000
                if r["basis_bps"] > 0:
                    usable.append(r)
            except DataError as err:
                r["skip"] = str(err)

        sym = engine.tracked_symbol
        if engine.summary()["state"] == "PENDING_OPEN" and sym not in {r["symbol"] for r in top}:
            decision = engine.interrupt("候选已退出热度前十，撤销开仓信号")
        elif sym or usable:
            # 一轮最多复核一个正基差候选。已有仓位即使离榜也要管理。
            sym = sym or max(usable, key=lambda x: x["basis_bps"])["symbol"]
            try:
                feed.pair(sym)
                decision, detail = self._step(sym)
                record.update(detail)
            except DataError as err:
                decision = engine.interrupt(str(err))
                record["data_error"] = str(err)
        else:
            checked = sum(r["basis_bps"] is not None for r in top)
            decision = dict(action="WAIT", reason=f"可比 {checked} 对，未见可复核的正向开仓价差")
        record.update(candidate=sym, decision=decision, account=engine.summary())
        return record


def observe(args):
    session = Session(engine=Engine(spot_fee_bps=args.spot_fee, perp_fee_bps=args.perp_fee,
                                    slippage_bps=args.slip, buffer_bps=args.buffer))
    path = Path("runs") / ("paper_" + str(clock_ms()) + ".jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    print("只读 OKX 公开行情 · 独立模拟账户 · 记录", path, flush=True)
    with path.open("x", encoding="utf8") as log:
        def write(obj):
            print(json.dumps(obj, ensure_ascii=False, allow_nan=False), file=log, flush=True)
        write(dict(type="start", version="0.1.0", args=vars(args), ts_ms=clock_ms()))
        code = 0
        try:
            for i in range(args.cycles):
                record = session.tick()
                write(dict(type="sample", received_ms=clock_ms(), **record))
                print(f"\n{cn(record['event_ms'])} 北京时间 · 有效 {record['covered']}/"
                      f"{record['universe']} · 入围 {record['eligible']} · 仅纸面模拟")
                display(record["top"])
                if record.get("extremes"):
                    (hi, gain), (lo, loss) = record["extremes"]
                    print(f"入围池最高 {hi} {gain:+.2f}% · 最低 {lo} {loss:+.2f}%")
                stats = record["forecast"]["stats"]
                print(f"独立方向观察 · 本轮新记录 {len(record['forecast']['issued'])} · "
                      f"累计可评分 {stats['scored']}，其中命中 {stats['hits']} · 不触发成交")
                for item in record["forecast"]["issued"]:
                    if item["horizon_min"] == 5:
                        label = {"UP": "偏涨", "DOWN": "偏跌", "WATCH": "观望"}[item["direction"]]
                        print(f"   {item['symbol']} · 新增 5 分钟判断 {label} · 只做统计")
                print(record["candidate"] or "—", record["decision"]["action"],
                      record["decision"]["reason"])
                print("账户 {status} · 已平仓 {closed_trades} · 已实现净额 "
                      "{realized_net:+.5f} 模拟 USDT".format(**record["account"]), flush=True)
                if record["account"]["state"] == "HALTED" or "data_error" in record:
                    code = 2
                    break
                if i + 1 < args.cycles:
                    time.sleep(args.interval)
        except DataError as err:
            write(dict(type="error", ts_ms=clock_ms(), decision=session.engine.interrupt(str(err))))
            print("采集停止，未使用演示数据替代。", err, file=sys.stderr)
            code = 2
        except KeyboardInterrupt:
            print("用户中止采集。")
            code = 130
        finally:
            status = session.engine.summary()
            write(dict(type="end", ts_ms=clock_ms(), account=status,
                       pending_forecasts=len(session.forecast.pending),
                       complete=status["state"] == "FLAT"
                       and code == 0))
            if status["state"] != "FLAT":
                print("本轮仍有未完成状态，标记未完成，不模拟强制平仓，不纳入完整绩效。")
        return code


def cost(value):
    f = float(value)
    if not 0 <= f <= 1000:
        raise argparse.ArgumentTypeError("成本需介于 0 和 1000 bp")
    return f


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cmd = cli.add_subparsers(dest="cmd", required=True)
    cmd.add_parser("snapshot", help="复算随包附带的真实历史快照")
    cmd.add_parser("demo", help="跑三组合成情景")
    watch = cmd.add_parser("watch", help="只读公开行情并模拟，不访问账户")
    watch.add_argument("--cycles", type=int, default=6, help="轮数，1 到 8640")
    watch.add_argument("--interval", type=int, default=10, help="两轮间等待秒数，5 到 60")
    watch.add_argument("--spot-fee", type=cost, default=10, help="单次现货费率假设，bp")
    watch.add_argument("--perp-fee", type=cost, default=5, help="单次永续费率假设，bp")
    watch.add_argument("--slip", type=cost, default=2, help="每次成交额外滑点，bp")
    watch.add_argument("--buffer", type=cost, default=5, help="收敛情景的净余量门槛，bp")
    args = cli.parse_args()
    if args.cmd == "demo":
        demo()
    elif args.cmd == "snapshot":
        snapshot()
    else:
        if not 1 <= args.cycles <= 8640 or not 5 <= args.interval <= 60:
            cli.error("轮数限 1 到 8640，间隔限 5 到 60 秒")
        return observe(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

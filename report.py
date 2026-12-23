"""Offline brief for the 2026-12-23 23:30:33 (UTC+8) OKX sample only."""

from html import escape


def _money(value: float) -> str:
    return f"{value / 1e8:,.2f} 亿" if value >= 1e8 else f"{value / 1e4:,.0f} 万"


def _price(value: float) -> str:
    return f"{value:,.12f}".rstrip("0").rstrip(".")


def _table(rows: list[dict], start: int) -> str:
    body = []
    for i, row in enumerate(rows, start):
        coin = escape(str(row["symbol"]))
        pct, bps, score = row["change_pct"], row["basis_bps"], row["score"]
        css = "up" if pct > 0 else "down" if pct < 0 else ""
        gap = "未复核" if i > 10 else "无对应报价" if bps is None else f"{bps:+.2f}"
        body.append(f"""
        <tr>
          <th scope="row"><i>{i:02}</i>{coin}</th>
          <td data-label="热度" class="score"><span class="bar"><span style="width:{score:.3f}%"></span></span>{score:.1f}</td>
          <td data-label="24h 涨跌" class="{css}">{pct:+.2f}%</td>
          <td data-label="最新价 · USDT">{_price(row['last'])}</td>
          <td data-label="估算成交额 · USDT">{_money(row['turnover'])}</td>
          <td data-label="买卖价差 · bp">{row['spread_bps']:.2f}</td>
          <td data-label="开仓基差 · bp" class="{'muted' if bps is None or i > 10 else ''}">{gap}</td>
        </tr>""")
    return f"""
    <table aria-label="第 {start} 至 {start + len(rows) - 1} 名">
      <thead><tr><th>币种</th><th>热度 / 100</th><th>24h 涨跌</th>
      <th>最新价 <small>USDT</small></th><th>估算成交额 <small>USDT</small></th>
      <th>买卖价差 <small>bp</small></th><th>开仓基差 <small>bp</small></th></tr></thead>
      <tbody>{''.join(body)}</tbody>
    </table>"""


_STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f4f7f8;color:#152d42;font:15px/1.65 system-ui,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1160px;margin:auto;padding:28px 36px}header,footer,.heading,.brand,.bar,.intro{display:flex;align-items:center}
header,footer,.heading,.intro{justify-content:space-between;gap:16px}header{border-bottom:1px solid #d1dce3;padding-bottom:16px}
.brand{gap:10px;color:#153950;font-size:14px;letter-spacing:1.3px;font-weight:750}
time,small,.muted,footer{color:#506879}time,.heading p,footer{font-size:13px}
h1,h2,p{margin:0}h1{font-size:clamp(27px,3.4vw,40px);letter-spacing:-1px;line-height:1.3;margin:6px 0}
h2{font-size:21px;line-height:1.45}.eyebrow{font-size:13px;font-weight:650;color:#076c66;letter-spacing:1px}
.intro{padding:28px 0 24px}.intro p{color:#4d6574}.stat{border-left:1px solid #bfd0d6;padding:0 20px 0 28px;display:flex;align-items:center;gap:16px}
.stat strong{font-size:54px;line-height:1;color:#087269}.stat span{font-size:14px;line-height:1.5}
.readout{border-left:4px solid #10847d;background:#e0f1ee;padding:16px 20px;color:#214844;line-height:1.8}
.heading{margin:28px 0 12px}.heading p{color:#4d6574}
table{border-collapse:collapse;width:100%;background:#fff;font-size:14px}
th,td{text-align:right;padding:10px 14px;white-space:nowrap;border-bottom:1px solid #e1e8ec}
thead th{background:#153950;font-size:13px;color:white;font-weight:550}
thead small{color:#c1d6de;font-size:11px}th:first-child{text-align:left}i{display:inline-block;width:31px;font-size:12px;color:#647987;font-style:normal;font-weight:500}
tbody tr:hover{background:#f3faf9}.up{color:#08715d;font-weight:650}.down{color:#b24436;font-weight:650}
.bar{display:inline-flex;vertical-align:middle;width:clamp(28px,7vw,90px);height:6px;background:#e4edee;margin-right:10px;border-radius:8px;overflow:hidden}
.bar span{background:#16948c;display:block;height:100%}.score{font-weight:650}
details{background:white}summary{padding:12px 16px;color:#146861;cursor:pointer;font-size:14px;font-weight:650}
.notes{margin:26px 0 20px}.notes p{font-size:14px;color:#405b6b;margin-top:7px}
a{color:#166c68;text-decoration:underline;text-underline-offset:3px}footer{border-top:1px solid #cfdae0;padding:15px 0;align-items:flex-start;flex-wrap:wrap}nav{display:flex;flex-wrap:wrap;gap:6px 18px}
@media(max-width:1060px){main{padding:22px 20px}th,td{padding:10px 7px}thead small{display:block}.bar{width:40px}}
@media(max-width:850px){
main{padding:18px 14px}.intro,header,.heading{display:block}.stat{border:0;padding:14px 0 0;gap:9px}.stat strong{font-size:28px}.stat br{display:none}
time{display:block;margin-top:8px}.intro{padding:18px 0}.intro p,.readout{font-size:14px}.readout{padding:13px 14px}
.heading{margin:20px 0 10px}.heading p{margin-top:4px}table,tbody{display:block}thead{display:none}
tbody tr{display:grid;grid-template-columns:1fr 1fr;gap:8px 10px;border-top:1px solid #dae5e7;padding:13px}
th,td{padding:0;border:0;text-align:left;min-width:0}tbody th{font-size:17px;grid-row:1;grid-column:1}i{width:24px}
td:before{content:attr(data-label);display:block;color:#566f7d;font-size:11px;font-weight:400}
td:nth-child(3){grid-row:1;grid-column:2;text-align:right;font-size:16px}td:nth-child(3):before{display:inline;margin-right:5px}
td:nth-child(2){grid-row:2;grid-column:span 2;display:flex;align-items:center;gap:8px}.bar{display:flex;flex:1;margin:0}
td{overflow-wrap:anywhere;white-space:normal}td:nth-child(5),td:last-child{text-align:right}footer{gap:6px}summary{border-top:1px solid #dae5e7}
}
@media print{body{background:white}main{padding:0}table{font-size:12px}th,td{padding:5px}details{display:none}tr,.notes,.readout{break-inside:avoid}}
"""


def render(rows: list[dict]) -> str:
    """Input is the ranked historical sample, never a feed of live quotes."""
    if len(rows) != 44 or any(not 1798039833000 <= r['ts_ms'] < 1798039834000 for r in rows):
        raise ValueError("本模板只适用于 2026-12-23 的指定历史样本")
    top = rows[:10]
    checked = [r for r in top if r["basis_bps"] is not None]
    negative = sum(r["basis_bps"] < 0 for r in checked)
    positive = sum(r["basis_bps"] > 0 for r in checked)
    first = top[0]
    high = max(rows, key=lambda r: r["change_pct"])
    low = min(rows, key=lambda r: r["change_pct"])
    example = f"{escape(str(first['symbol']))} 的 24 小时涨跌幅为 {first['change_pct']:+.2f}%"
    if first["basis_bps"] is not None:
        example += f"，同一批次的开仓基差为 {first['basis_bps']:+.2f} bp"
    sign = "基差均为负" if negative == len(checked) and checked else f"其中 {negative} 个基差为负"
    overview = (f"前 {len(top)} 名中，{len(checked)} 个有对应现货报价，{sign}。"
                f"其余 {len(top) - len(checked)} 个没有匹配到现货报价。")
    verdict = ("按买现货、卖永续的方向，所有可配对品种在扣费前就没有正价差。"
               if not positive and checked else "一批报价无法验证下一刻能否成交。")
    more = (f"<details><summary>查看其余 {len(rows)-10} 个入围币种</summary>"
            f"{_table(rows[10:], 11)}</details>" if len(rows) > 10 else "")
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>热门永续合约研究快报 · 2026-12-23</title><style>{_STYLE}</style></head>
<body><main>
<header><div class="brand"><svg width="34" height="26" viewBox="0 0 34 26" aria-hidden="true">
<path d="M1 15h7L13 4l6 18 5-11 3 4h6" fill="none" stroke="#0b8278" stroke-width="3" stroke-linejoin="round"/></svg>
PERP PULSE LAB</div><time datetime="2026-12-23T23:30:33+08:00">北京时间 2026-12-23 23:30:33　·　单次快照</time></header>
<section class="intro"><div><div class="eyebrow">OKX　/　USDT 线性永续合约</div>
<h1>热门币的期现价差</h1>
<p>288 个合格加密资产合约中，{len(rows)} 个通过流动性筛选，复核热度前 {len(top)} 名。</p></div>
<div class="stat"><strong>0</strong><span>笔模拟开仓<br>（本次快照）</span></div></section>
<section class="readout"><strong>{example}。</strong> {overview}{verdict}</section>
<section><div class="heading"><h2>热度前 {len(top)} 名</h2><p>入围池领涨　<b class="up">{escape(high['symbol'])} {high['change_pct']:+.2f}%</b>　 领跌　<b class="down">{escape(low['symbol'])} {low['change_pct']:+.2f}%</b></p></div>
{_table(top, 1)}{more}</section>
<section class="notes"><h2>如何读这张表</h2>
<p><b>筛选</b>　24 小时估算成交额至少 1,000 万 USDT，永续买卖价差不超过 20 bp。估算成交额按标的币成交量乘以最新价计算，与逐笔成交额汇总会有差异。</p>
<p><b>排序</b>　在入围池中，估算成交额的百分位占 60%，滚动 24 小时涨跌幅绝对值的百分位占 40%。热度不代表预期收益。</p>
<p><b>基差</b>　（永续买一价 ÷ 现货卖一价 − 1）× 10,000，单位为基点（1 bp = 0.01%）。负值表示卖出永续的报价低于买入现货的报价。只有前 {len(top)} 名核对了现货。</p>
<p><b>范围</b>　报价来自相近时刻的独立快照，未验证两边同时成交的可能性。基差尚未扣除手续费、滑点及平仓成本，单次观察不能证明策略有盈利能力。</p></section>
<footer><nav aria-label="公开数据来源">
<a href="https://www.okx.com/api/v5/public/instruments?instType=SWAP">合约列表</a>
<a href="https://www.okx.com/api/v5/market/tickers?instType=SWAP">永续行情</a>
<a href="https://www.okx.com/api/v5/market/tickers?instType=SPOT">现货行情</a>
<a href="https://www.okx.com/docs-v5/zh/">OKX 接口文档</a></nav>
<span>行情链接返回最新值，本页保留采样时的数值。</span></footer>
</main></body></html>"""

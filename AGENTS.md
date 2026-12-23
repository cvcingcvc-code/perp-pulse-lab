# Perp Pulse Lab

本项目为公开行情驱动的研究工具。进入项目先读 CODEX_LONG_TASK.md、PROJECT_STATUS.md、README.md 及 experiments/ledger.jsonl 末尾，检查现有改动后继续。优先修复上一次尚未验证的最小问题。

- 仅公开只读行情与本地模拟账本，无私有接口、账户、密钥、签名交易、交易所测试网或实盘路径。不要加入从模拟切换真实执行的选项。
- 禁止将合成数据和真实观测混用。历史快照必须保留采集时间，旧行情不能替代网络故障。记录失败实验、观望、拒绝、掉榜和未完成持仓。
- 成本、数据和基线固定后每次只改变一个研究变量。研究阈值不能因为几笔结果被自动放宽。
- 验收命令为 python -m unittest discover -v、python pulse.py snapshot、python pulse.py demo。联网检查另记，单测在断网条件下通过。
- 每轮更新 PROJECT_STATUS.md 和 experiments/ledger.jsonl，附下一条可直接执行的命令。报告使用中文。勿提交运行数据、凭证、缓存。

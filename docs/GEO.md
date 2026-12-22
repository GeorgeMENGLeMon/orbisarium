# Geo 研究观察台

在 Library → 观察简报中，Geo 将公开的采集结果与本地 Radar 投影分开展示。使用已有 Orbisarium 安装时，工作库和个人笔记仍保持原有位置。旧配置的 ion-sol 等 ID 保持兼容，交互名称已改为 Geo。

## 运行

先按 [DEVELOPMENT.md](DEVELOPMENT.md) 安装开发环境。在 Radar 自身的环境中运行 `python -m admissions_radar.top200`，生成个人快照。然后在 Orbisarium 根目录运行以下命令，将示例路径替换为实际 Radar 目录。

```bash
app/.venv/bin/python -m getinfo.collector_v2.geo --radar /path/to/radar --refresh
./orbi-run
```

只有 CSV 时可先同步团队记录。没有真实个人阅读库时，可以指定同一个新目录进行隔离试用。

```bash
app/.venv/bin/python -m getinfo.collector_v2.geo --overlay "$HOME/.local/share/orbisarium/geo-test" --refresh
./orbi-run --demo --state "$HOME/.local/share/orbisarium/geo-test"
```

这两种模式各自使用独立的 V2 数据库与 blobs。请在同一个目录内持续积累快照。工作台按钮只刷新公开来源。CLI 的 --radar 参数只读导入机构、榜单、招生记录、团队与研究者线索，不读取私人备注。未连接远端数据库或启用常驻计时器。

## 证据范围与复核

- 公开列表在 geo_sources.py 维护。RSS 单次每个源至多 80 项，博客索引可只有标题，预印本保留摘要，按文档地址合并跨领域发布。日期缺失时保留未知，列表只代表已收录条目。
- SEC 抓取 7 家公司的 XBRL companyfacts，取最近 8 份可解析 10-Q/10-K 中选定的美元科目。逐行保留起止日期，不能把年初至今的现金流直接视作单季数。
- 招聘按雇主、职位编号去重，基线不算新增。后续成功扫描才会累加未见次数。列表规模大幅下降时暂停计数。两次未见仅为疑似下架，撤帖、人员裁减和岗位净增长需各自证据。geo_scans 和 geo_history 保留历次观测。
- 学校、研究者和团队为本地线索。研究者的会议代码来自历史论文记录，需再核对任职、合作关系及具体周期。招募页独立于私有记录。
- 选择 1–8 条已采集的公开资料保存证据笺。外部模型分析限显式点击，沿用当前阅读台模型运行时、隐私检查与预算，外发问题和每条至多 1600 字符的公开摘录及来源。请勿在提问中写入私人信息。模型只提出待审建议，不能自动审批、订阅新链接。界面未启用模型时可保存本地摘录。
- 手动核对原文后输入判断，相同问题的后续判断指向上一版本。界面列出最近 12 份草案和判断，底层保存历史。不应把验证候选材料或模型回答写成已执行实验。

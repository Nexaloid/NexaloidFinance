# 金融数据来源与许可

本目录记录金融域的数据来源。实际源文件位于外部磁盘，不随仓库分发；哈希与许可证清单由
`tools/build_finance_dict.py` 写入 `data/releases/domain_dicts/finance.manifest.json`。

| 来源 | 内容 | 位置 | 许可 |
|---|---|---|---|
| THUOCL | 财经词表 | `G:\WordHub\THUOCL\data\THUOCL_caijing.txt` | MIT |
| Sogou 词典 | 金融/保险/会计/审计/期货等 35 个子词表 | `G:\WordHub\SogouDict\txt\` | 未知，仅内部使用 |
| 财联社历史新闻 | 2014–2024 归档，1.32M 篇 | `F:\Data\CLS`（仓库外） | 内部数据，不对外分发 |
| 冻结财经新闻 | 2026-07-14/15 两天语料 | `E:\Finowth\FinowthNexaloid\state\regression` | 内部数据 |
| 人工复核词表 | extra / expansion / score floors | `data/reviewed/` | 内部派生元数据 |

## 语料仓库说明

财联社语料仓库（`F:\Data\CLS`）包含：

```text
raw\          原始 HTML（1,339,995 页）
parsed\       articles.jsonl.gz（规范记录）
index\        cls.db（SQLite + FTS5 trigram）
manifests\    warehouse.manifest.json
```

解析与仓库构建脚本在本仓库 `tools/parse_cls_news.py`、`tools/build_cls_warehouse.py`；
仓库本身的说明见 `F:\Data\CLS\README.md`。

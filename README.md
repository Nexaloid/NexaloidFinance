# NexaloidFinance

Nexaloid 的**金融领域仓库**。通用能力（分词核心、通用词典工厂、通用实体模型）留在
`Nexaloid` / `NexaloidData` / `NexaloidBMES`；本仓库只放金融专属的源数据、标注、产物与工具。

依赖方向是单向的：本仓库依赖通用仓库，通用仓库不依赖本仓库。

## 目录

```text
data/
  sources/        词典源与语料来源清单、许可说明
  reviewed/       人工复核的金融词表（extra / expansion / score floors）
  tasks/
    entity_llm/   金融实体标注（5 套：冻结新闻、CLS 两批、试点、批次 2）
    entity_finance/  金融实体模型 JSON、训练清单、锚点
    candidates/   CLS 语料候选（未知串与评分）
    reports/      金融实验、候选发现、预标注可行性、下游验证
  releases/
    domain_dicts/ finance.tsv 与 audit/rejects（生成物，gitignore，manifest 记录 SHA）
    bmes-finance/ entity_bmes_finance.nxbmes（生成物，gitignore，manifest 记录 SHA）
tools/            金融专属脚本
manifests/        依赖版本、迁移记录、发布版本矩阵
docs/             迁移与决策文档
```

## 依赖

| 依赖 | 用途 | 默认位置 | 覆盖变量 |
|---|---|---|---|
| `Nexaloid` | 分词核心与 Python 绑定 | `../Nexaloid` | `NEXALOID_CORE_DIR` |
| `NexaloidData` | THUOCL/Sogou 源与基础词典 | `../NexaloidData` | — |
| `NexaloidBMES` | 通用训练器/导出器/评测工具 | `../NexaloidBMES` | `NEXALOID_BMES_DIR` |

`tools/_bmes.py` 负责解析这些路径；缺少依赖时工具会直接报错，不做隐式回退。

## 构建与验证

```powershell
cd F:\Code\03_OpenCode\Nexaloid\NexaloidFinance

# 1. 重建金融词典（2,494 词）
python tools/build_finance_dict.py
python tools/check_finance_release.py

# 2. 准备训练数据（通用 trainer 在 NexaloidBMES）
python tools/prepare_finance_bmes_augmentation.py `
  --labels data/tasks/entity_llm/finance_news_labels.jsonl `
  --labels data/tasks/entity_llm/cls_archive_labels.jsonl `
  --labels data/tasks/entity_llm/cls_full_labels.jsonl `
  --labels data/tasks/entity_llm/pilot_reviewed_labels.jsonl `
  --labels data/tasks/entity_llm/batch2_reviewed_labels.jsonl `
  --anchors data/tasks/entity_finance/entity_finance_anchors.jsonl `
  --anchor-repeat 20 --out-dir <build-dir>

# 3. 训练与导出（通用工具，在 NexaloidBMES）
python ..\NexaloidBMES\tools\train_entity_llm_perceptron.py --data-dir <build-dir> --out <model.json> ...
python ..\NexaloidBMES\tools\export_nxbmes.py --model <model.json> --out data\releases\bmes-finance\... --manifest ...

# 4. 金融质量门
python tools/check_finance_entity_quality.py --model ... --cases ... --artifact ... --plugin ...
```

## 当前版本

| 项 | 值 |
|---|---|
| 金融词典 | 2,494 词，SHA `d187c915…` |
| 金融实体模型 | v9，JSON SHA `105ab587…` |
| 实体产物 | SHA `9afa32c9…`，823,595 特征，2,227 组，推荐 margin 90 |

## 许可

- THUOCL：MIT；
- Sogou 词典：来源许可未知，仅内部使用；
- 财联社历史语料：内部数据，不对外分发；
- 详细来源与哈希见 `data/sources/` 与 `data/releases/domain_dicts/finance.manifest.json`。

## 发行版

本仓库内置 vendored 的 `domainkit/`（规范副本在 `NexaloidData/domainkit`），发布由 `domain.json` 驱动。

```powershell
python tools/release.py --version 0.9.0 --plugin <nexaloid_plugin_entity_bmes.dll>
python tools/validate_repo.py
python tools/publish.py --version 0.9.0 --dry-run    # 需要 gh CLI
```

产物：`releases/<version>/`、`releases/index.json`、`releases/nexaloid-finance-<version>.zip`。
门禁不通过不会产出半成品。

使用方式：

- Python：`runtime/loader.py`（转发 `domainkit.loader`）校验全部文件 SHA256 后装载分词器；
- 下游：`FINOWTH_NEXALOID_FINANCE_RELEASE=<release 目录>`，服务读取 `release.json` 并校验；
- CI：`.github/workflows/ci.yml` 跑配置与发行清单校验，`release.yml` 对已发布资产做审计。

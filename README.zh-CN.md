# NexaloidFinance

Nexaloid 的**金融领域仓库**。通用能力（分词核心、通用词典工厂、通用实体模型）留在
`Nexaloid` / `NexaloidData` / `NexaloidBMES`；本仓库只放金融专属的源数据、标注、产物与工具。

依赖方向是单向的：本仓库依赖通用仓库，通用仓库不依赖本仓库。

[English](README.md) · **中文**

## 实体模型权重

data/tasks/entity_finance/entity_finance_perceptron.json 是 40 MB 的训练权重，不在版本控制里。它由 NexaloidBMES 的通用 trainer 从本仓库的标注语料训练得到，作为 [model-v2026.1202.6](https://github.com/Nexaloid/NexaloidFinance/releases/tag/model-v2026.1202.6) 发布。

需要质量门禁或打包时先取回：

`console
python tools/fetch_model.py            # 最新
python tools/fetch_model.py --version 2026.1202.6
`

脚本会校验发布附带的 SHA-256。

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
| 实体产物 | SHA `9afa32c9…`，823,595 特征，proposal gate 65,536 组 |

## 运行时前置条件

实体产物只包含模型，运行还需要匹配的实体 CandidateProvider 插件：

- v9 产物的 proposal gate 为 65,536 组（pair 1,034 / triple 25,937），必须使用
  **2026-11-25（`Nexaloid` 提交 `3c167da`）之后**构建的插件；更早的插件固定 256 组，
  加载时报 `plugin error`；
- 已发布的 `Nexaloid` 0.1.34 及更早版本内置的是 7 月插件，不能加载 v9 产物；
  下一个核心版本会内置修复后的插件；
- 本地/下游可用 `python tools/build_entity_plugin.py` 从 `NexaloidBMES` 源码构建宿主平台插件。

`domainkit.loader` 在装载前会校验 `release.json` 的全部文件哈希、产物 magic
（`NXBMES01`）、`compat.artifact_format` 与 `compat.core`（源码 `dev` 版本跳过），
并校验产物清单里的 `artifact_sha256`。插件加载失败时会附带 proposal gate 规模和最低插件版本提示。

## 许可

- THUOCL：MIT；
- Sogou 词典：来源许可未知，仅内部使用；
- 财联社历史语料：内部数据，不对外分发；
- 详细来源与哈希见 `data/sources/` 与 `data/releases/domain_dicts/finance.manifest.json`。

## 发行版

发行自动完成：推送 `vX.Y.Z` tag（或在 Actions 手动触发 `Release` 工作流），CI 会构建、
跑门禁、提交发行元数据、创建 GitHub Release 并回验资产。本地 `tools/publish.py` 仅作备用。

```powershell
git tag v2026.12.01 && git push origin v2026.12.01     # 触发自动发版（tag 用发布日期）
python tools/validate_repo.py                 # 本地校验
```

产物：`releases/<version>/`、`releases/index.json`、`releases/nexaloid-finance-<version>.zip`。

使用方式：

- Python：`runtime/loader.py`（转发 `domainkit.loader`）校验全部文件 SHA256 后装载分词器；
- 下游：`FINOWTH_NEXALOID_FINANCE_RELEASE=<release 目录>`，服务读取 `release.json` 并校验；
- CI：`.github/workflows/ci.yml` 跑配置与发行清单校验。

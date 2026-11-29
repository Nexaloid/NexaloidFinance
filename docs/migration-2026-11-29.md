# 金融域迁移记录（2026-11-29）

## 背景

按照「主体通用、领域独立成仓」的要求，把散落在 `NexaloidData` 与 `NexaloidBMES` 中的
金融专属内容迁出，建立 `NexaloidFinance`。通用仓库此后不再包含金融数据、工具与门禁。

## 源版本

| 仓库 | 迁移时 commit |
|---|---|
| NexaloidData | `2707c67` |
| NexaloidBMES | `3d8fc3c` |
| Nexaloid | `3c167da` |

## 迁出清单

### 来自 NexaloidData

- 工具 9 个：`analyze_finance_corpus.py`、`build_finance_dict.py`、`build_finance_expansion_candidates.py`、
  `check_finance_release.py`、`classify_finance_candidates.py`、`parse_cls_news.py`、
  `convert_cls_to_corpus.py`、`build_cls_label_sentences.py`、`build_cls_warehouse.py`
- `data/reviewed/finance_*.tsv`（5 个）
- `data/tasks/finance_candidates/`（2 个）
- `data/tasks/reports/finance-*.md`（2 个）
- 生成物 `data/releases/domain_dicts/finance.*`（4 个，未入库）

### 来自 NexaloidBMES

- 标注 5 套 + manifest（10 个）：`finance_news`、`cls_archive`、`cls_full`、`pilot_reviewed`、`batch2_reviewed`
- `data/tasks/entity_finance/`：模型 JSON、训练清单；`entity_finance_anchors.jsonl`
- 工具 3 个：`build_finance_label_sentences.py`、`prepare_finance_bmes_augmentation.py`、`check_finance_entity_quality.py`
- 报告 3 份：金融实验、NER 预标注可行性、下游验证
- 生成物 `data/releases/bmes-finance/`（未入库）

## 路径适配

- 新增 `tools/_bmes.py`：解析 `Nexaloid` / `NexaloidBMES` 位置（支持 `NEXALOID_CORE_DIR`、
  `NEXALOID_BMES_DIR` 覆盖），并把 `NexaloidBMES/tools` 加入 `sys.path`；
- `prepare_finance_bmes_augmentation.py` 的 `--base-dir` 默认指向 `NexaloidBMES/data/tasks/entity_release_combined`；
- 其余工具的 `ROOT` 现在自然指向本仓库，`data/reviewed`、`data/releases` 等路径不变。

## 验证

迁移后从新仓重建：

- `finance.tsv`：2,494 词，SHA `d187c915…`（与迁移前一致）；
- 实体产物 `entity_bmes_finance.nxbmes`：SHA `9afa32c9…`（与迁移前一致）；
- `check_finance_release.py`、`check_finance_entity_quality.py` 通过。

## 历史

跨仓移动不保留 git 历史；历史保留在旧仓库对应路径下，可通过上表的 commit 追溯。

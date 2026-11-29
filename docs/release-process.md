# 发行流程

1. **构建**：`python tools/release.py --version <x.y.z>`
   - 重建 `finance.tsv` → `check_finance_release`
   - 导出实体产物 → `check_finance_entity_quality`（gate 输入为 `data/tasks/entity_finance/holdout_frozen.jsonl`）
   - 任一门禁失败即中止，不留半成品
2. **产物**：`releases/<version>/` + `releases/index.json` + `releases/nexaloid-finance-<version>.zip`
3. **校验**：`SHA256SUMS`；`release.json` 记录 dict/entity SHA、指标、构建 commit
4. **消费**：
   - Python：`runtime/loader.py`
   - Rust/FinowthNexaloid：`FINOWTH_NEXALOID_FINANCE_RELEASE=<dir>`
5. **回滚**：`releases/index.json` 里保留历史版本，把 `status` 改为 `archived` 即可
6. **入库策略**：`release.json`/`SHA256SUMS`/`README.md`/`index.json` 入库；词典、产物、zip 不入库，可逐字节重建

## 版本约定

- `version`：语义化版本（当前 0.9.0）
- 内容一致性由 `dict.sha256` / `entity.sha256` 保证，与版本号解耦
- `compat.core` 必须与运行中的 Nexaloid 核心版本一致，否则加载直接报错
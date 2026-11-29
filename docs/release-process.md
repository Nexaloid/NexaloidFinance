# 发行流程

## 构建与门禁

```powershell
python tools/release.py --version <x.y.z> --plugin <nexaloid_plugin_entity_bmes.dll>
```

按 `domain.json` 执行：重建 `finance.tsv` → `check_finance_release` → 导出实体产物 →
`check_finance_entity_quality`。任一门禁失败即中止，不留半成品。

## 产物

- `releases/<version>/`：`release.json`、`dict/`、`entity/`、`SHA256SUMS`、`README.md`、`LICENSES/`
- `releases/index.json`：版本索引（current / archived）
- `releases/nexaloid-finance-<version>.zip`

## 校验

- `python tools/validate_repo.py`：配置、kit 版本、发行清单与 SHA256SUMS 一致性
- `python tools/audit_release.py --release-dir <dist> --version <x.y.z>`：对已发布资产做审计
- CI：`.github/workflows/ci.yml`（每次推送）与 `release.yml`（手动触发审计）

## 发布

```powershell
python tools/publish.py --version <x.y.z> --dry-run   # 预览
python tools/publish.py --version <x.y.z>             # 打 tag、创建 Release、上传资产
```

发布在本地执行，因为词典构建依赖外部词典源；CI 负责发布后的资产审计。

## 消费

- Python：`runtime/loader.py`
- Rust/FinowthNexaloid：`FINOWTH_NEXALOID_FINANCE_RELEASE=<dir>`

## 回滚

`releases/index.json` 保留历史版本，把目标版本标为 `current` 即可。

## 入库策略

`release.json`、`SHA256SUMS`、`README.md`、`index.json`、`domainkit/` 入库；
词典、实体产物、zip 不入库，可逐字节重建。

## 版本约定

- `version`：语义化版本（当前 0.9.0）
- 内容一致性由 `dict.sha256` / `entity.sha256` 保证，与版本号解耦
- `compat.core` 必须与运行中的 Nexaloid 核心版本一致，否则加载直接报错

# 发行流程

发行由 GitHub Actions 自动完成：推送 `vX.Y.Z` tag，或在 Actions 里手动触发 `Release`
工作流（输入版本号）。本地 `tools/publish.py` 仅作为备用通道。

## 自动化流程（`.github/workflows/release.yml`）

1. 检出本仓 + `Nexaloid` 核心 + `NexaloidBMES`（公开仓库，按 main 拉取）；
2. 安装 Zig 并构建核心与实体插件；
3. `python tools/ci_release.py --version X.Y.Z --plugin <plugin> --out <临时目录>`：
   - 用**已提交**的 `data/releases/domain_dicts/finance.tsv` 与模型重建实体产物，
     不依赖外部词典源；
   - 跑词典门禁（`check_finance_release.py`）与实体门禁（`check_finance_entity_quality.py`）；
   - 若该版本尚无追踪元数据：写入 `releases/<version>/` 并合并 `releases/index.json`；
   - 若已存在：比对 `dict.sha256` / `entity.sha256`，不一致直接失败（发行不可变）。
4. `python tools/validate_repo.py` 校验仓库一致性；
5. 提交并推送发行元数据（`chore: release X.Y.Z`）；
6. 创建 GitHub Release 并上传全部资产（词表、产物、清单、zip）；
7. 下载已发布资产回验（`tools/audit_release.py`）。

任一步失败即中止，不会留下半成品；同一版本不可重复发布。

## 词典变更

`data/releases/domain_dicts/finance.tsv` 是发行输入，已入库。词典来源于
THUOCL/Sogou 与人工复核词表，重建需要本地源：

```powershell
python tools/build_finance_dict.py
python tools/check_finance_release.py
git add data/releases/domain_dicts/finance.tsv
```

提交后走正常的 tag 发版流程。

## 本地备用

```powershell
python tools/release.py --version <x.y.z> --plugin <plugin>     # 本地构建
python tools/publish.py --version <x.y.z> --dry-run             # 预览
python tools/publish.py --version <x.y.z>                       # 打 tag 并发布（需要 gh 登录）
```

## 校验与回滚

- `python tools/validate_repo.py`：配置、kit 版本、发行清单与 SHA256SUMS 一致性
- `python tools/audit_release.py --release-dir <dist> --version <x.y.z>`：审计已发布资产
- 回滚：把 `releases/index.json` 里目标版本标为 `current`

## 入库策略

`release.json`、`SHA256SUMS`、`README.md`、`index.json`、`domainkit/`、词典 TSV 入库；
实体产物与 zip 不入库，可逐字节重建。

## 版本约定

- `version`：语义化版本（当前 0.9.0）
- 内容一致性由 `dict.sha256` / `entity.sha256` 保证，与版本号解耦
- `compat.core` 必须与构建时检出的 Nexaloid 核心版本一致，否则加载直接报错

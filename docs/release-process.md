# 发行流程

发行由 GitHub Actions 自动完成：推送 `vX.Y.Z` tag，或在 Actions 里手动触发 `Release`
工作流（输入发布日期）。本地 `tools/publish.py` 仅作为备用通道。

## 自动化流程（`.github/workflows/release.yml`）

1. 检出本仓 + `Nexaloid` 核心 + `NexaloidBMES`（公开仓库，按 main 拉取）；
2. 安装 Zig 并构建核心与实体插件；
3. `python tools/ci_release.py --version X.Y.Z --plugin <plugin> --out <临时目录>`：
   - 用**已提交**的 `data/releases/domain_dicts/finance.tsv` 与模型重建实体产物，
     不依赖外部词典源；
   - 跑词典门禁（`check_finance_release.py`）与实体门禁（`check_finance_entity_quality.py`）；
   - 若该版本尚无追踪元数据：写入 `releases/<version>/` 并合并 `releases/index.json`；
   - 若已存在：比对文件清单（路径）、`dict.sha256` / `entity.sha256`，以及除产物清单
     （其字节含构建绝对路径、不可复现）外的全部文件哈希，任一不一致直接失败（发行不可变）。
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
- `python tools/audit_release.py --release-dir <dist> --version <x.y.z>`：审计已发布资产，
  逐项比对 SHA256SUMS、`release.json` 的 `files` 全清单与仓库内追踪副本
- 回滚：把 `releases/index.json` 里目标版本标为 `current`

## 入库策略

`release.json`、`SHA256SUMS`、`README.md`、`index.json`、`domainkit/`、词典 TSV 入库；
实体产物、`entity/*.manifest.json` 与 zip 不入库（见 `.gitignore`），可从模型与工具逐字节重建。
因此**克隆下来的 `releases/<version>/` 不含二进制**，`domainkit.loader` 会明确报
"release file missing"；需要可加载的目录时，下载 Release 里的 zip 并解压。本地重新构建过的
旧产物若残留，会按哈希被 loader 拒绝，不会静默混用。

## 版本约定

- `version`：语义化版本（当前 0.9.0）
- 内容一致性由 `dict.sha256` / `entity.sha256` 与 `files` 清单保证，与发布日期解耦
- `compat.core`：构建与门禁所用的 Nexaloid 核心版本；`domainkit.loader` 要求运行时
  由核心的 `nx_core_satisfies` 判定：接受区间形式 `>=1.0,<2`（新发布使用）或裸最小版本；源码构建的 `dev` 版本跳过比较。1.0 之前“同 major.minor”的规则已废弃
- `compat.artifact_format`：实体产物格式，新发行为 `nxbmes.v3`（词典段 zlib 压缩，体积约为 v2 的 1/4）；已发布的 v2 包仍可装载（0.9.0 元数据里的 `ES01`
  是历史占位值，loader 作为兼容别名接受）

## 插件要求

实体产物只描述模型，运行还需要实体 CandidateProvider 插件：

- 0.9.0 的产物 `proposal_gate` 为 65536 组（pair 1,034 / triple 25,937），必须使用
  **2026-11-25（Nexaloid `3c167da`）之后**构建的插件；更早的插件固定 256 组，加载时报
  `plugin error`；
- 已发布的 Nexaloid 0.1.34 及更早版本内置的是 7 月插件，不能加载 0.9.0 产物；
- 本地可用 `python tools/build_entity_plugin.py` 从 `NexaloidBMES/plugins/entity_bmes_plugin.zig`
  构建宿主平台插件；CI 发版时从同一源码构建。

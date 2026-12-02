# nexaloid-finance 2026.12.02

Nexaloid 领域发行包（运行时）。包含领域词典、实体产物，以及可选的插件二进制；不含训练数据。

## 内容

| 文件 | 说明 |
|---|---|
| `dict/finance.tsv` | 领域词典，2494 词，SHA256 `d187c9158081880c3d5de95e868022ddcb02411b1353cab9ad001144864bbff2` |
| `entity/entity_bmes_finance.nxbmes` | 实体产物，SHA256 `8cf4e7a6986ebd649fdb73cb5bb83789634932378936ff2938329518d8bfeeb8` |
| `entity/entity_bmes_finance.manifest.json` | 产物清单 |
| `lib/linux-x64/libnexaloid_plugin_entity_bmes.so` | 解码器插件（linux-x64），SHA256 `0d60fe366ac22ba1b9436c38d113e472512ed0b32b86ba7b6f15fa1506731381` |
| `lib/windows-x64/nexaloid_plugin_entity_bmes.dll` | 解码器插件（windows-x64），SHA256 `d69d6aab4f2ce2ccd1c157d9e333af848c42046f634b201e39ab23c0b86e9b32` |
| `release.json` | 版本、兼容性、校验和、指标、构建来源 |
| `SHA256SUMS` | 全部文件校验和 |

## 使用

一个调用即可装载词典与插件（校验文件、检查核心版本、按平台选插件）：

```c
NxStatus status = nx_load_domain_bundle(engine, "<release-dir>", NULL);
```

```python
tokenizer.load_domain_bundle("<release-dir>")
```

本包自带插件二进制，装载时无需另外提供插件路径。
- 下游服务：把发行包目录传给对应的 release 配置项（例如 `FINOWTH_NEXALOID_FINANCE_RELEASE`）。

## 兼容性

- 核心版本 `>=1.0.1,<2`
- 插件 ABI `2`
- 产物格式 `nxbmes.v3`

不满足兼容性时加载会直接报错，不会静默降级。

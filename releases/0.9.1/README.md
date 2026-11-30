# nexaloid-finance 0.9.1

Nexaloid 领域发行包（运行时）。包含用户词典与实体产物，不含训练数据。

## 内容

| 文件 | 说明 |
|---|---|
| `dict/finance.tsv` | 用户词典，2494 词，SHA256 `d187c9158081880c3d5de95e868022ddcb02411b1353cab9ad001144864bbff2` |
| `entity/entity_bmes_finance.nxbmes` | 实体产物，SHA256 `9afa32c9d2bbc09863834b5a65849f1657e8ab447a9c0a51400c5656908b2773` |
| `entity/entity_bmes_finance.manifest.json` | 产物清单 |
| `release.json` | 版本、兼容性、校验和、指标、构建来源 |
| `SHA256SUMS` | 全部文件校验和 |

## 使用

- Python：`domainkit.loader.load_release_tokenizer(...)` 会校验全部文件后装载；
- 下游服务：把发行包目录传给对应的 release 配置项（例如 `FINOWTH_NEXALOID_FINANCE_RELEASE`）。

## 兼容性

- 核心版本 `0.1.35`
- 插件 ABI `2`
- 产物格式 `nxbmes.v2`

不满足兼容性时加载会直接报错，不会静默降级。

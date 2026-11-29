# nexaloid-finance 0.9.0

Nexaloid 金融领域发行包（运行时）。包含用户词典与实体产物，不含训练数据。

## 内容

| 文件 | 说明 |
|---|---|
| `dict/finance.tsv` | 用户词典，2494 词，SHA256 `d187c9158081880c3d5de95e868022ddcb02411b1353cab9ad001144864bbff2` |
| `entity/entity_bmes_finance.nxbmes` | 实体产物，SHA256 `9afa32c9d2bbc09863834b5a65849f1657e8ab447a9c0a51400c5656908b2773` |
| `entity/entity_bmes_finance.manifest.json` | 产物清单（特征数、推荐 margin、指标） |
| `release.json` | 版本、兼容性、校验和、指标、构建来源 |
| `SHA256SUMS` | 全部文件校验和 |

## Python

```python
import json, sys
from pathlib import Path
sys.path.insert(0, r"<Nexaloid>/bindings/python/src")
from nexaloid import Tokenizer

release = Path(r"<本发行包目录>")
manifest = json.loads((release / "release.json").read_text(encoding="utf-8"))
tok = Tokenizer(dict_path=Path("<Nexaloid>/data/dict/nexaloid.tsv"))
tok.load_userdict(release / manifest["dict"]["path"])
tok.load_plugin(
    Path("<Nexaloid>/core/zig-out/bin/nexaloid_plugin_entity_bmes.dll"),
    json.dumps({
        "artifact": str(release / manifest["entity"]["path"]),
        "min_margin": manifest["entity"]["min_margin"],
    }),
)
```

## Rust / FinowthNexaloid

把 `FINOWTH_NEXALOID_FINANCE_RELEASE` 指向本目录即可；服务会读取 `release.json`，
校验词典与产物的 SHA256，并使用其中的 `min_margin`。

## 兼容性

- 核心版本 `0.1.30`
- 插件 ABI `2`
- 产物格式 `ES01`

不满足兼容性时加载会直接报错，不会静默降级。

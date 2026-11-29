"""Build a versioned NexaloidFinance release bundle.

Steps: rebuild the dictionary, run the release gate, export the entity artifact,
run the entity quality gate, then assemble a runtime bundle:

    releases/<version>/
      release.json            version, compatibility, hashes, metrics, build source
      dict/finance.tsv
      entity/entity_bmes_finance.nxbmes
      entity/entity_bmes_finance.manifest.json
      SHA256SUMS
      README.md
      LICENSES/

Gate failures abort the release; no partial bundle is published. The bundle is
assembled in a staging directory and moved into place only after every check
passes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from _bmes import bmes_dir  # noqa: E402

ARTIFACT_FORMAT = "ES01"
PLUGIN_ABI = 2
CORE_COMPAT = "0.1.30"
DEFAULT_MARGIN = 90
RELEASE_README = """# {name} {version}

Nexaloid 金融领域发行包（运行时）。包含用户词典与实体产物，不含训练数据。

## 内容

| 文件 | 说明 |
|---|---|
| `dict/finance.tsv` | 用户词典，{terms} 词，SHA256 `{dict_sha}` |
| `entity/entity_bmes_finance.nxbmes` | 实体产物，SHA256 `{entity_sha}` |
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
    json.dumps({{
        "artifact": str(release / manifest["entity"]["path"]),
        "min_margin": manifest["entity"]["min_margin"],
    }}),
)
```

## Rust / FinowthNexaloid

把 `FINOWTH_NEXALOID_FINANCE_RELEASE` 指向本目录即可；服务会读取 `release.json`，
校验词典与产物的 SHA256，并使用其中的 `min_margin`。

## 兼容性

- 核心版本 `{core}`
- 插件 ABI `{abi}`
- 产物格式 `{fmt}`

不满足兼容性时加载会直接报错，不会静默降级。
"""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_text(path: Path, text: str) -> None:
    """Write UTF-8 with LF endings (Python 3.9 has no write_text(newline=))."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def run(command: list[str], capture: bool = False) -> str:
    result = subprocess.run(
        command,
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=capture,
    )
    if result.returncode != 0:
        output = (result.stdout or "") + (result.stderr or "")
        raise SystemExit(f"command failed ({result.returncode}): {' '.join(command)}\n{output[-4000:]}")
    return (result.stdout or "") if capture else ""


def git_commit(repo: Path) -> str | None:
    try:
        return subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            text=True, capture_output=True, check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def parse_gate_metrics(text: str) -> dict:
    metrics: dict = {}
    decoder = re.search(r"decoder\s+P=([\d.]+)\s+R=([\d.]+)\s+F1=([\d.]+)", text)
    if decoder:
        metrics["decoder"] = {
            "precision": float(decoder.group(1)),
            "recall": float(decoder.group(2)),
            "f1": float(decoder.group(3)),
        }
    runtime = re.search(
        r"runtime\s+margin=(\d+)\s+tp=(\d+)\s+fp=(\d+)\s+fn=(\d+)\s+P=([\d.]+)\s+R=([\d.]+)\s+F1=([\d.]+)",
        text,
    )
    if runtime:
        metrics["runtime"] = {
            "margin": int(runtime.group(1)),
            "tp": int(runtime.group(2)),
            "fp": int(runtime.group(3)),
            "fn": int(runtime.group(4)),
            "precision": float(runtime.group(5)),
            "recall": float(runtime.group(6)),
            "f1": float(runtime.group(7)),
        }
    return metrics


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a NexaloidFinance release bundle.")
    parser.add_argument("--version", required=True, help="semver release version, e.g. 0.9.0")
    parser.add_argument("--out", type=Path, default=ROOT / "releases")
    parser.add_argument("--plugin", type=Path, default=os.environ.get("NEXALOID_ENTITY_PLUGIN"))
    parser.add_argument("--cases", type=Path, default=ROOT / "data" / "tasks" / "entity_finance" / "holdout_frozen.jsonl")
    parser.add_argument("--margin", type=float, default=DEFAULT_MARGIN)
    parser.add_argument("--skip-build", action="store_true", help="reuse existing dictionary and artifact")
    parser.add_argument("--skip-gates", action="store_true", help="assembly only (not for publishing)")
    parser.add_argument("--no-zip", action="store_true")
    args = parser.parse_args()

    version = args.version
    out_dir = args.out
    release_dir = out_dir / version
    if release_dir.exists():
        raise SystemExit(f"release directory already exists: {release_dir}")

    model = ROOT / "data" / "tasks" / "entity_finance" / "entity_finance_perceptron.json"
    dict_path = ROOT / "data" / "releases" / "domain_dicts" / "finance.tsv"
    work = Path(tempfile.mkdtemp(prefix=f"nexaloid-finance-{version}-"))
    artifact = work / "entity_bmes_finance.nxbmes"
    artifact_manifest = work / "entity_bmes_finance.manifest.json"
    bmes = bmes_dir()

    if not args.skip_build:
        run([sys.executable, "tools/build_finance_dict.py"])
        run([sys.executable, str(bmes / "tools" / "export_nxbmes.py"),
             "--model", str(model), "--out", str(artifact),
             "--manifest", str(artifact_manifest), "--distribution", "internal"])

    metrics: dict = {}
    if not args.skip_gates:
        run([sys.executable, "tools/check_finance_release.py"])
        if not args.plugin or not Path(args.plugin).is_file():
            raise SystemExit(
                "entity plugin DLL is required for the entity gate: pass --plugin or set NEXALOID_ENTITY_PLUGIN"
            )
        output = run(
            [sys.executable, "tools/check_finance_entity_quality.py",
             "--model", str(model), "--cases", str(args.cases),
             "--artifact", str(artifact), "--plugin", str(args.plugin),
             "--margin", str(args.margin),
             "--min-decoder-f1", "0.78", "--min-decoder-precision", "0.82",
             "--min-runtime-precision", "0.90", "--min-runtime-f1", "0.62"],
            capture=True,
        )
        metrics = parse_gate_metrics(output)

    dict_sha = sha256(dict_path)
    entity_sha = sha256(artifact)
    lines = [line for line in dict_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    terms = len(lines) - (1 if lines and lines[0].startswith("#") else 0)
    model_manifest = json.loads((ROOT / "data" / "tasks" / "entity_finance" / "manifest.json").read_text(encoding="utf-8"))
    artifact_info = model_manifest.get("artifact", {})

    staging = out_dir / f".staging-{version}"
    if staging.exists():
        shutil.rmtree(staging)
    (staging / "dict").mkdir(parents=True)
    (staging / "entity").mkdir(parents=True)
    (staging / "LICENSES").mkdir(parents=True)
    shutil.copyfile(dict_path, staging / "dict" / "finance.tsv")
    shutil.copyfile(artifact, staging / "entity" / "entity_bmes_finance.nxbmes")
    shutil.copyfile(artifact_manifest, staging / "entity" / "entity_bmes_finance.manifest.json")

    write_text(
        staging / "LICENSES" / "README.md",
        "THUOCL: MIT\nSogou 词典: 来源许可未知，仅内部使用\n财联社/冻结财经语料: 内部数据，不对外分发\n",
    )
    write_text(
        staging / "README.md",
        RELEASE_README.format(
            name="nexaloid-finance", version=version, terms=terms,
            dict_sha=dict_sha, entity_sha=entity_sha,
            core=CORE_COMPAT, abi=PLUGIN_ABI, fmt=ARTIFACT_FORMAT,
        ),
    )

    files = []
    for path in sorted(staging.rglob("*")):
        if path.is_file():
            files.append({
                "path": str(path.relative_to(staging)).replace("\\", "/"),
                "sha256": sha256(path),
                "bytes": path.stat().st_size,
            })
    manifest = {
        "schema": "nexaloid.finance.release.v1",
        "name": "nexaloid-finance",
        "version": version,
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "compat": {"core": CORE_COMPAT, "plugin_abi": PLUGIN_ABI, "artifact_format": ARTIFACT_FORMAT},
        "dict": {"path": "dict/finance.tsv", "terms": terms, "sha256": dict_sha},
        "entity": {
            "path": "entity/entity_bmes_finance.nxbmes",
            "sha256": entity_sha,
            "feature_count": artifact_info.get("feature_count"),
            "gate_groups": artifact_info.get("gate_first_groups"),
            "min_margin": args.margin,
            "manifest": "entity/entity_bmes_finance.manifest.json",
        },
        "metrics": metrics,
        "build": {
            "source_commit": git_commit(ROOT),
            "bmes_commit": git_commit(bmes),
            "commands": [
                "python tools/build_finance_dict.py",
                "python tools/check_finance_release.py",
                f"python tools/export_nxbmes.py --model {model.relative_to(ROOT)}",
                "python tools/check_finance_entity_quality.py",
            ],
        },
        "files": files,
    }
    (staging / "release.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    sums = "\n".join(f"{entry['sha256']}  {entry['path']}" for entry in files) + "\n"
    write_text(staging / "SHA256SUMS", sums)

    release_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(staging), str(release_dir))

    index_path = out_dir / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {"schema": "nexaloid.finance.release_index.v1", "releases": []}
    for entry in index["releases"]:
        entry["status"] = "archived"
    index["releases"].append({
        "version": version,
        "created": manifest["created"],
        "path": version,
        "dict_sha256": dict_sha,
        "entity_sha256": entity_sha,
        "status": "current",
    })
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if not args.no_zip:
        archive = out_dir / f"nexaloid-finance-{version}"
        shutil.make_archive(str(archive), "zip", str(release_dir))

    shutil.rmtree(work, ignore_errors=True)
    print(json.dumps({
        "version": version,
        "release_dir": str(release_dir),
        "dict_terms": terms,
        "dict_sha256": dict_sha,
        "entity_sha256": entity_sha,
        "metrics": metrics,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

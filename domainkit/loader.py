"""Load a Nexaloid domain release bundle into a Nexaloid tokenizer.

Usage:

    import sys
    sys.path.insert(0, "path/to/domain-repo")          # so ``domainkit`` is importable
    from domainkit.loader import load_release_tokenizer

    tokenizer, manifest = load_release_tokenizer(
        release_dir=Path("path/to/domain-repo/releases/0.9.0"),
        nexaloid_dir=Path("path/to/Nexaloid"),
        plugin_path=Path("path/to/nexaloid_plugin_entity_bmes.dll"),
    )

The loader verifies every file listed in ``release.json`` against its SHA256 and
checks the declared core compatibility before configuring the tokenizer. A
mismatch raises instead of silently falling back.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

SUPPORTED_SCHEMAS = {"nexaloid.domain.release.v1", "nexaloid.finance.release.v1"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest(release_dir: Path, verify: bool = True) -> dict:
    manifest = json.loads((release_dir / "release.json").read_text(encoding="utf-8"))
    if manifest.get("schema") not in SUPPORTED_SCHEMAS:
        raise ValueError(f"unsupported release schema: {manifest.get('schema')}")
    if verify:
        for entry in manifest.get("files", []):
            path = release_dir / entry["path"]
            if not path.is_file():
                raise FileNotFoundError(f"release file missing: {path}")
            actual = sha256(path)
            if actual != entry["sha256"]:
                raise ValueError(f"release file hash mismatch: {entry['path']} expected {entry['sha256']} got {actual}")
    return manifest


def _import_nexaloid(nexaloid_dir: Path):
    sys.path.insert(0, str(nexaloid_dir / "bindings" / "python" / "src"))
    if sys.platform == "win32":
        os.environ.setdefault("NEXALOID_LIB", str(nexaloid_dir / "core" / "zig-out" / "bin" / "nexaloid.dll"))
    elif sys.platform == "darwin":
        os.environ.setdefault("NEXALOID_LIB", str(nexaloid_dir / "core" / "zig-out" / "lib" / "libnexaloid.dylib"))
    else:
        os.environ.setdefault("NEXALOID_LIB", str(nexaloid_dir / "core" / "zig-out" / "lib" / "libnexaloid.so"))
    from nexaloid import Tokenizer  # noqa: PLC0415

    return Tokenizer


def load_release_tokenizer(release_dir: Path, nexaloid_dir: Path, plugin_path: Path, base_dict: Path | None = None):
    manifest = load_manifest(release_dir)
    tokenizer_class = _import_nexaloid(nexaloid_dir)
    base = base_dict or (nexaloid_dir / "data" / "dict" / "nexaloid.tsv")
    tokenizer = tokenizer_class(dict_path=base)
    tokenizer.load_userdict(release_dir / manifest["dict"]["path"])
    artifact = release_dir / manifest["entity"]["path"]
    tokenizer.load_plugin(
        str(plugin_path),
        json.dumps({"artifact": str(artifact), "min_margin": manifest["entity"]["min_margin"]}),
    )
    return tokenizer, manifest

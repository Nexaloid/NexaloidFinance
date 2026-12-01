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

The loader verifies, before configuring the tokenizer:

* the release schema and every file hash listed in ``release.json``;
* the entity artifact magic (``NXBMES01``) and, when the artifact manifest is
  available, that its recorded ``artifact_sha256`` matches the artifact;
* the declared ``compat.artifact_format`` against the artifact manifest;
* the native core version against ``compat.core`` (``major.minor`` must match
  and the runtime must not be older). Source builds that report a ``dev``
  version are exempt because there is no meaningful version to compare.

A mismatch raises instead of silently falling back. A plugin that fails to load
is reported with the artifact's proposal-gate size and the minimum plugin
source revision, because artifacts produced after 2026-11-25 need a plugin with
a dynamic proposal gate; release packages built before that revision reject
artifacts with more than 256 gate groups with a bare "plugin error".
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import sys
from pathlib import Path

SUPPORTED_SCHEMAS = {
    "nexaloid.domain.release.v2",
    "nexaloid.domain.release.v1",
    "nexaloid.finance.release.v1",
}
ARTIFACT_MAGIC = b"NXBMES01"
# ``ES01`` is the value used by the 0.9.0 release metadata; it never matched the
# real artifact format. Accept it for published bundles, but require new
# releases to declare ``nxbmes.v2``.
LEGACY_ARTIFACT_FORMATS = {"ES01"}
PLUGIN_REVISION_HINT = "Nexaloid commit 3c167da (2026-11-25) or newer"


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
                raise FileNotFoundError(
                    f"release file missing: {path}. Release bundles do not track binaries; "
                    "download and extract the GitHub release zip first."
                )
            actual = sha256(path)
            if actual != entry["sha256"]:
                raise ValueError(
                    f"release file hash mismatch: {entry['path']} expected {entry['sha256']} got {actual}"
                )
    return manifest


def _native_library(nexaloid_dir: Path) -> Path:
    override = os.environ.get("NEXALOID_LIB")
    if override:
        return Path(override)
    if sys.platform == "win32":
        return nexaloid_dir / "core" / "zig-out" / "bin" / "nexaloid.dll"
    if sys.platform == "darwin":
        return nexaloid_dir / "core" / "zig-out" / "lib" / "libnexaloid.dylib"
    return nexaloid_dir / "core" / "zig-out" / "lib" / "libnexaloid.so"


def native_runtime_version(nexaloid_dir: Path) -> str | None:
    """Return the native ``nx_runtime_version()`` string, or None if unavailable."""
    library = _native_library(nexaloid_dir)
    if not library.is_file():
        return None
    try:
        native = ctypes.CDLL(str(library))
        native.nx_runtime_version.restype = ctypes.c_char_p
        return native.nx_runtime_version().decode("utf-8")
    except (OSError, AttributeError):
        return None


def _parse_version(text: str) -> tuple[int, int, int] | None:
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)", text.strip())
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def native_core_satisfies(nexaloid_dir: Path, required: str) -> bool | None:
    """Ask the native core whether it satisfies ``required``.

    Returns None when the library or the symbol is unavailable, letting the caller decide
    how strict to be. Delegating here is deliberate: the rule used to be re-implemented in
    Python, Zig and Rust, and the three had drifted apart.
    """
    library = _native_library(nexaloid_dir)
    if not library.is_file():
        return None
    try:
        native = ctypes.CDLL(str(library))
        native.nx_core_satisfies.restype = ctypes.c_int
        native.nx_core_satisfies.argtypes = [ctypes.c_char_p]
        return bool(native.nx_core_satisfies(required.encode("utf-8")))
    except (OSError, AttributeError):
        return None


def check_core_compat(manifest: dict, nexaloid_dir: Path) -> None:
    """Raise when the native core does not satisfy the declared requirement."""
    required_text = (manifest.get("compat") or {}).get("core")
    if not required_text:
        return
    actual_text = native_runtime_version(nexaloid_dir)
    if not actual_text:
        return
    verdict = native_core_satisfies(nexaloid_dir, str(required_text))
    if verdict is None:
        # An older core that predates the symbol: fall back to the legacy comparison rather
        # than silently accepting a bundle it may not be able to load.
        required = _parse_version(str(required_text).split(",")[0].lstrip(">="))
        actual = _parse_version(actual_text)
        if required is None or actual is None or "dev" in actual_text:
            return
        verdict = actual[:2] == required[:2] and actual >= required
    if not verdict:
        raise RuntimeError(
            f"release requires core {required_text}, native runtime is {actual_text}"
        )


def _artifact_manifest(release_dir: Path, manifest: dict) -> dict:
    relative = (manifest.get("entity") or {}).get("manifest")
    if not relative:
        return {}
    path = release_dir / relative
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def check_artifact(release_dir: Path, manifest: dict, artifact: Path) -> None:
    """Verify the artifact magic, its manifest hash, and the declared format."""
    with artifact.open("rb") as handle:
        magic = handle.read(len(ARTIFACT_MAGIC))
    if magic != ARTIFACT_MAGIC:
        raise ValueError(f"unsupported entity artifact magic {magic!r} in {artifact.name}")

    artifact_manifest = _artifact_manifest(release_dir, manifest)
    recorded = artifact_manifest.get("artifact_sha256")
    if recorded:
        actual_sha = sha256(artifact)
        if recorded != actual_sha:
            raise ValueError(
                f"artifact manifest does not describe {artifact.name}: expected {recorded} got {actual_sha}"
            )

    declared = (manifest.get("compat") or {}).get("artifact_format")
    actual = artifact_manifest.get("artifact_format")
    if declared and actual and declared != actual and declared not in LEGACY_ARTIFACT_FORMATS:
        raise ValueError(f"release declares artifact format {declared!r}; artifact is {actual!r}")


def _plugin_failure_hint(release_dir: Path, manifest: dict) -> str:
    artifact_manifest = _artifact_manifest(release_dir, manifest)
    gate = artifact_manifest.get("proposal_gate") or {}
    gate_parts = [
        f"{key}={gate[key]}"
        for key in ("capacity", "pair_count", "triple_count")
        if key in gate
    ]
    gate_text = f" (proposal gate: {', '.join(gate_parts)})" if gate_parts else ""
    return (
        f"entity plugin failed to load{gate_text}. This artifact needs a plugin built from "
        f"{PLUGIN_REVISION_HINT}; older packages reject artifacts whose proposal gate has "
        "more than 256 groups with a bare 'plugin error'."
    )


def _import_nexaloid(nexaloid_dir: Path):
    sys.path.insert(0, str(nexaloid_dir / "bindings" / "python" / "src"))
    library = _native_library(nexaloid_dir)
    os.environ.setdefault("NEXALOID_LIB", str(library))
    from nexaloid import Tokenizer  # noqa: PLC0415

    return Tokenizer


def _host_platform() -> str:
    import platform

    system = platform.system().lower()
    os_name = {"windows": "windows", "darwin": "macos", "linux": "linux"}.get(system, system)
    machine = platform.machine().lower()
    arch = "arm64" if machine in {"arm64", "aarch64"} else "x64"
    return f"{os_name}-{arch}"


def bundled_plugin(release_dir: Path, manifest: dict, platform_key: str | None = None) -> Path | None:
    """Return the provider binary shipped inside the bundle, if any.

    Bundles built with a bundled provider are self-contained; older ones are not and the
    caller must still pass `plugin_path`.
    """
    key = platform_key or _host_platform()
    for entry in manifest.get("plugins") or []:
        platforms = entry.get("platforms") or {}
        binary = platforms.get(key)
        if binary is None and len(platforms) == 1:
            binary = next(iter(platforms.values()))
        if binary is None:
            continue
        path = release_dir / binary["path"]
        if path.is_file():
            return path
    return None


def load_release_tokenizer(release_dir: Path, nexaloid_dir: Path, plugin_path: Path | None = None, base_dict: Path | None = None):
    manifest = load_manifest(release_dir)
    artifact = release_dir / manifest["entity"]["path"]
    check_artifact(release_dir, manifest, artifact)
    check_core_compat(manifest, nexaloid_dir)
    resolved_plugin = plugin_path or bundled_plugin(release_dir, manifest)
    if resolved_plugin is None:
        raise RuntimeError(
            "bundle carries no provider binary for this platform and no plugin_path was given; "
            "rebuild the release with --plugin, or pass plugin_path explicitly"
        )
    tokenizer_class = _import_nexaloid(nexaloid_dir)
    base = base_dict or (nexaloid_dir / "data" / "dict" / "nexaloid.tsv")
    tokenizer = tokenizer_class(dict_path=base)
    tokenizer.load_userdict(release_dir / manifest["dict"]["path"])
    try:
        tokenizer.load_plugin(
            str(resolved_plugin),
            json.dumps({"artifact": str(artifact), "min_margin": manifest["entity"]["min_margin"], "thread_safe": True}),
        )
    except Exception as error:  # noqa: BLE001 - re-raised with the release context
        tokenizer.close()
        raise RuntimeError(f"{_plugin_failure_hint(release_dir, manifest)} Original error: {error}") from error
    return tokenizer, manifest

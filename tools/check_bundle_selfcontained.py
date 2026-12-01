"""Verify that a domain bundle produced by releasekit is self-contained.

The two halves of "one-call domain loading" live in different repositories: `releasekit`
writes the bundle, and the C ABI's `nx_load_domain_bundle` consumes it. Nothing else checks
that they agree, so a change to either side could break installation without any gate
noticing.

This builds the bundle layout with releasekit's own helpers, then loads it through the real
native loader and asserts both the domain dictionary and the bundled provider are active.

    python tools/check_bundle_selfcontained.py --nexaloid-dir ..\\Nexaloid
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from domainkit import releasekit  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--nexaloid-dir", type=Path, default=ROOT.parent / "Nexaloid")
    parser.add_argument(
        "--artifact",
        type=Path,
        default=ROOT.parent / "Nexaloid" / "data" / "entity" / "entity_bmes_perceptron.nxbmes",
    )
    args = parser.parse_args()

    platform = releasekit.host_platform()
    print(f"platform\t{platform}")

    plugin_name = {
        "windows": "nexaloid_plugin_entity_bmes.dll",
        "macos": "nexaloid_plugin_entity_bmes.dylib",
        "linux": "nexaloid_plugin_entity_bmes.so",
    }[platform.split("-")[0]]

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        plugin = work / plugin_name
        subprocess.run(
            [
                "zig", "build-lib", "-O", "ReleaseFast", "-mcpu", "baseline",
                "-dynamic", "-lc", f"-femit-bin={plugin}",
                str(args.nexaloid_dir / "tools" / "entity_bmes_plugin.zig"),
            ],
            check=True,
        )

        # Same helpers the release path uses, so this exercises production code.
        specs = releasekit.parse_plugin_specs([f"{platform}={plugin}"])
        assert specs and specs[0][0] == platform, specs
        entries = releasekit.bundled_plugin_entries(
            specs, "entity/entity_bmes.nxbmes", {"min_margin": 35.0}, 2
        )
        assert len(entries) == 1, entries
        entry = entries[0]
        assert entry["platforms"][platform]["path"] == f"lib/{platform}/{plugin_name}", entry
        print(f"plugins_entry\t{entry['name']}\t{list(entry['platforms'])}")

        # Materialize the bundle exactly as releasekit.main would.
        bundle = work / "nexaloid-test-domain-0.1.0"
        (bundle / "dict").mkdir(parents=True)
        (bundle / "entity").mkdir(parents=True)
        (bundle / "lib" / platform).mkdir(parents=True)
        dict_path = bundle / "dict" / "testdomain.tsv"
        dict_path.write_text("供应链碳足迹核算\t12.0\tn\n", encoding="utf-8", newline="\n")
        artifact = bundle / "entity" / "entity_bmes.nxbmes"
        shutil.copyfile(args.artifact, artifact)
        shutil.copyfile(plugin, bundle / "lib" / platform / plugin_name)

        manifest = {
            "schema": "nexaloid.domain.release.v1",
            "name": "nexaloid-test-domain",
            "domain": "testdomain",
            "date": "2026.12.01",
            "kit_version": releasekit.KIT_VERSION,
            "compat": {"core": ">=1.0,<2", "plugin_abi": 2, "artifact_format": "nxbmes.v3"},
            "dict": {"path": "dict/testdomain.tsv", "terms": 1, "sha256": releasekit.sha256(dict_path)},
            "entity": {
                "path": "entity/entity_bmes.nxbmes",
                "sha256": releasekit.sha256(artifact),
                "min_margin": 35.0,
            },
            "plugins": entries,
        }
        (bundle / "release.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )

        # The generated README must describe the bundled plugin rather than the old
        # "pass the plugin separately" advice.
        readme = releasekit.release_readme(
            {"name": "nexaloid-test-domain"}, manifest
        )
        assert f"lib/{platform}/{plugin_name}" in readme, readme
        assert "nx_load_domain_bundle" in readme, readme
        assert "需自行提供插件路径" not in readme, readme
        print("release_readme\tdescribes bundled plugin")

        # Load it through the native loader.
        python_src = args.nexaloid_dir / "bindings" / "python" / "src"
        sys.path.insert(0, str(python_src))
        import os

        if sys.platform == "win32":
            os.environ.setdefault(
                "NEXALOID_LIB", str(args.nexaloid_dir / "core" / "zig-out" / "bin" / "nexaloid.dll")
            )
        else:
            os.environ.setdefault(
                "NEXALOID_LIB", str(args.nexaloid_dir / "core" / "zig-out" / "lib" / "libnexaloid.so")
            )
        from nexaloid import Tokenizer  # noqa: E402

        tokenizer = Tokenizer()
        try:
            tokenizer.load_domain_bundle(bundle)
            tokens = tokenizer.tokenize("供应链碳足迹核算用于云海数据研究院")
            by_source = {}
            for token in tokens:
                by_source.setdefault(token.source, []).append(token.text)
            assert "domain_dict" in by_source, by_source
            assert "plugin" in by_source, by_source
            print(f"loaded\tdomain_dict={by_source['domain_dict']}\tplugin={by_source['plugin']}")
        finally:
            tokenizer.close()

    print("bundle_selfcontained_ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
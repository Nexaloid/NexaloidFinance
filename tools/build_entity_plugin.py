"""Build the entity CandidateProvider plugin from the NexaloidBMES source tree.

The entity artifact alone cannot run; the tokenizer needs the matching plugin.
Artifacts produced after 2026-11-25 use a dynamic proposal gate and are rejected
by plugins built before that revision (they cap the gate at 256 groups). Build
the plugin from the same source revision as the model when the release does not
bundle one.

    python tools/build_entity_plugin.py
    python tools/build_entity_plugin.py --out build/nexaloid_plugin_entity_bmes.dll

Requires ``zig`` on PATH. The output path is printed as JSON.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _bmes import FINANCE_ROOT, bmes_dir  # noqa: E402

PLUGIN_NAME = "nexaloid_plugin_entity_bmes"


def platform_suffix() -> str:
    if sys.platform == "win32":
        return ".dll"
    if sys.platform == "darwin":
        return ".dylib"
    return ".so"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Nexaloid entity plugin.")
    parser.add_argument("--bmes-dir", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--optimize", default="ReleaseFast")
    parser.add_argument(
        "--target",
        help="zig target triple for a cross build, e.g. x86_64-linux-gnu",
    )
    args = parser.parse_args()

    bmes = (args.bmes_dir or bmes_dir()).resolve()
    source = bmes / "plugins" / "entity_bmes_plugin.zig"
    if not source.is_file():
        raise SystemExit(f"plugin source missing: {source}")
    zig = shutil.which("zig")
    if not zig:
        raise SystemExit("zig not found on PATH; install Zig 0.16.0 to build the plugin")

    out = args.out or (FINANCE_ROOT / "build" / f"{PLUGIN_NAME}{platform_suffix()}")
    out = out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    command = [
        zig,
        "build-lib",
        f"-O{args.optimize}",
        "-mcpu",
        "baseline",
        "-dynamic",
        "-lc",
        f"-femit-bin={out}",
        str(source),
    ]
    if args.target:
        # The target flag has to precede the source; zig accepts it anywhere, but keeping it next
        # to the other flags makes the emitted binary's platform unambiguous.
        command.insert(2, "-target")
        command.insert(3, args.target)
    result = subprocess.run(command, cwd=bmes, text=True)
    if result.returncode != 0:
        raise SystemExit(f"zig build failed with exit code {result.returncode}")
    if not out.is_file():
        raise SystemExit(f"expected plugin was not produced: {out}")
    print(json.dumps({
        "plugin": str(out),
        "bytes": out.stat().st_size,
        "source": str(source),
        "bmes_dir": str(bmes),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

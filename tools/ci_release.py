"""CI helper: build a release bundle into a scratch directory, then track metadata.

Used by ``.github/workflows/release.yml`` because CI builds outside the working
tree (``--out $RUNNER_TEMP/...``) and must not overwrite tracked metadata.

- Rebuilds the bundle from the committed dictionary and model (``--skip-dict-build``).
- If ``releases/<date>`` is already tracked, verifies the rebuilt ``files`` path set,
  the dictionary/entity hashes, and every file except the build-path-dependent entity
  manifest, then publishes that build (immutability check).
- Otherwise copies the tracked metadata (``release.json``/``README.md``/
  ``SHA256SUMS``/``LICENSES``) into ``releases/<date>`` and merges
  ``releases/index.json`` so the workflow can commit the new metadata. The
  repository intentionally tracks metadata only; bundles ship as release assets.

The bundle directory (with binaries) is printed as JSON for the publish step.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(command: list[str]) -> None:
    result = subprocess.run(command, cwd=ROOT, text=True)
    if result.returncode != 0:
        raise SystemExit(f"command failed ({result.returncode}): {' '.join(command)}")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build and track a release bundle in CI.")
    parser.add_argument("--date", required=True)
    parser.add_argument(
        "--plugin",
        type=str,
        action="append",
        required=True,
        help="Provider binary, repeat per platform, optionally as <platform>=<path>",
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--margin", type=float, default=None)
    args = parser.parse_args()

    # A release is a bad time to discover that a published bundle was altered: verify the tracked
    # tree first, so the comparison below is against bundles that are still what they were built as.
    integrity = ROOT / "tools" / "check_release_integrity.py"
    if integrity.is_file():
        # CI checks out the tracked metadata only; the payload lives in the GitHub release.
        run([sys.executable, str(integrity), "--record-missing-hashes", "--allow-missing-payload"])
        run([sys.executable, str(integrity), "--allow-missing-payload"])

    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable, "tools/release.py",
        "--date", args.date,
        *(item for spec in args.plugin for item in ("--plugin", spec)),
        "--skip-dict-build",
        "--out", str(out),
    ]
    if args.margin is not None:
        command += ["--margin", str(args.margin)]
    run(command)

    fresh = out / args.date
    fresh_manifest = read_json(fresh / "release.json")
    tracked = ROOT / "releases" / args.date

    if tracked.is_dir():
        tracked_manifest = read_json(tracked / "release.json")
        for section in ("dict", "entity"):
            expected = tracked_manifest[section]["sha256"]
            actual = fresh_manifest[section]["sha256"]
            if expected != actual:
                raise SystemExit(
                    f"{section} hash mismatch for {args.date}: tracked {expected} != rebuilt {actual}; "
                    "releases are immutable, bump the version instead"
                )
        tracked_files = {entry["path"]: entry["sha256"] for entry in tracked_manifest.get("files", [])}
        fresh_files = {entry["path"]: entry["sha256"] for entry in fresh_manifest.get("files", [])}
        if set(tracked_files) != set(fresh_files):
            raise SystemExit(
                f"file list mismatch for {args.date}: "
                f"missing={sorted(set(tracked_files) - set(fresh_files))} "
                f"extra={sorted(set(fresh_files) - set(tracked_files))}; "
                "releases are immutable, bump the version instead"
            )
        # Provider binaries under lib/ are compiled on the release host and are not tracked
        # in the repository, so their bytes cannot be verified against anything the repo
        # holds; a different toolchain would fail the comparison for no data reason. The
        # data sections above and the file layout below are still enforced.
        #
        # The entity manifest embeds build paths (artifact/model), so its bytes are also
        # not reproducible across machines.
        def verifiable(path: str) -> bool:
            return not path.startswith("lib/") and not path.endswith(".manifest.json")

        changed = sorted(
            path for path in tracked_files
            if verifiable(path) and tracked_files[path] != fresh_files[path]
        )
        if changed:
            raise SystemExit(
                f"file hash mismatch for {args.date}: {changed}; "
                "releases are immutable, bump the version instead"
            )
        print(json.dumps({"mode": "verify", "date": args.date, "bundle": str(fresh)}, ensure_ascii=False))
        return 0

    tracked.mkdir(parents=True, exist_ok=True)
    for name in ("release.json", "README.md", "SHA256SUMS"):
        shutil.copyfile(fresh / name, tracked / name)
    if (fresh / "LICENSES").is_dir():
        shutil.copytree(fresh / "LICENSES", tracked / "LICENSES", dirs_exist_ok=True)

    index_path = ROOT / "releases" / "index.json"
    index = read_json(index_path) if index_path.is_file() else {"schema": "nexaloid.domain.release_index.v1", "releases": []}
    for entry in index["releases"]:
        entry["status"] = "archived"
    index["releases"] = [entry for entry in index["releases"] if entry.get("date") != args.date]
    index["releases"].append({
        "date": args.date,
        "created": fresh_manifest["created"],
        "path": args.date,
        "dict_sha256": fresh_manifest["dict"]["sha256"],
        "entity_sha256": fresh_manifest["entity"]["sha256"],
        "status": "current",
    })
    write_json(index_path, index)
    print(json.dumps({"mode": "adopt", "date": args.date, "bundle": str(fresh)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

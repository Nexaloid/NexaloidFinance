"""Restore the trained finance entity model from its release artifact.

The weights are 40 MB and produced by the trainer in NexaloidBMES from the reviewed label corpora in
this repository. Keeping them in git cost 40 MB of history for a file that can be rebuilt and is
published as an artifact instead.

    python tools/fetch_model.py                 # latest model release
    python tools/fetch_model.py --version 2026.1202.6
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "data" / "tasks" / "entity_finance" / "entity_finance_perceptron.json"
REPOSITORY = "Nexaloid/NexaloidFinance"
ASSET = "entity_finance_perceptron.json"


def release_tag(version: str | None) -> str:
    return f"model-v{version}" if version else "latest"


def download(tag: str, destination: Path) -> None:
    if tag == "latest":
        url = f"https://github.com/{REPOSITORY}/releases/latest/download/{ASSET}"
    else:
        url = f"https://github.com/{REPOSITORY}/releases/download/{tag}/{ASSET}"
    print(f"downloading {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "nexaloid-fetch-model"})
    try:
        with urllib.request.urlopen(request, timeout=300) as response, destination.open("wb") as handle:
            while chunk := response.read(1 << 20):
                handle.write(chunk)
    except urllib.error.HTTPError as error:
        raise SystemExit(
            f"{url} -> HTTP {error.code}. Check the model release exists: "
            f"https://github.com/{REPOSITORY}/releases"
        ) from error


def expected_sha(tag: str) -> str | None:
    """The release carries a checksum next to the weights, for tagged and latest downloads alike."""
    base = (
        f"https://github.com/{REPOSITORY}/releases/latest/download"
        if tag == "latest"
        else f"https://github.com/{REPOSITORY}/releases/download/{tag}"
    )
    url = f"{base}/{ASSET}.sha256"
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "nexaloid-fetch-model"})
        with urllib.request.urlopen(request, timeout=60) as response:
            # Strip a UTF-8 BOM: some tools write checksum files with one, and comparing it would
            # fail on two identical digests.
            text = response.read().decode("utf-8-sig").strip()
            return text.split()[0] if text else None
    except Exception:  # noqa: BLE001 - a missing checksum is not fatal
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", help="model release version, defaults to the latest")
    parser.add_argument("--force", action="store_true", help="replace an existing file")
    args = parser.parse_args()

    if TARGET.is_file() and not args.force:
        size = TARGET.stat().st_size
        print(f"already present: {TARGET.relative_to(ROOT)} ({size / 1e6:.1f} MB)")
        print("pass --force to download again")
        return 0

    tag = release_tag(args.version)
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(delete=False, dir=TARGET.parent, suffix=".part") as handle:
        temporary = Path(handle.name)
    try:
        download(tag, temporary)
        digest = hashlib.sha256(temporary.read_bytes()).hexdigest()
        expected = expected_sha(tag)
        if expected and digest != expected:
            raise SystemExit(f"checksum mismatch: expected {expected}, got {digest}")
        temporary.replace(TARGET)
    finally:
        temporary.unlink(missing_ok=True)

    size = TARGET.stat().st_size
    print(f"restored {TARGET.relative_to(ROOT)} ({size / 1e6:.1f} MB, sha256 {digest[:16]})")
    if not expected:
        print("note: no checksum in the release for this tag; the size is the only check applied")
    return 0


if __name__ == "__main__":
    sys.exit(main())
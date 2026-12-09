from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FINANCE = ROOT / "data" / "releases" / "domain_dicts" / "finance.tsv"
DEFAULT_FLOORS = ROOT / "data" / "reviewed" / "finance_score_floors.tsv"
SCORE_MARGIN = 0.5
NEWS_TERMS = {"闪迪", "利弗莫尔", "BOSS直聘", "中概股", "美股", "跌超"}
# Sorted term-only hash from finance.tsv after the 2026-11-25 corpus expansion
# (86 reviewed extra terms: 64 finance terms + 22 finance entities).
BASELINE_TERM_COUNT = 2_488
BASELINE_TERMS_SHA256 = "5d9e2dc63fbc50c1868de4f6f5c8aed6d017c9cfc41c23b2772e8118561a65e5"


def load_finance(path: Path) -> list[tuple[str, float]]:
    rows: list[tuple[str, float]] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8", newline="") as file:
        for row in csv.reader(file, delimiter="\t"):
            if not row or row[0].startswith("#"):
                continue
            if len(row) < 2 or not row[0] or row[0] in seen:
                raise ValueError(f"invalid finance dictionary row: {row}")
            score = float(row[1])
            if not math.isfinite(score):
                raise ValueError(f"invalid finance score: {row}")
            seen.add(row[0])
            rows.append((row[0], score))
    return rows


def validate_term_set(rows: list[tuple[str, float]]) -> None:
    words = {word for word, _ in rows}
    if not NEWS_TERMS.issubset(words):
        raise AssertionError(f"required finance news terms missing: {sorted(NEWS_TERMS - words)}")
    baseline = words - NEWS_TERMS
    digest = hashlib.sha256("".join(f"{word}\n" for word in sorted(baseline)).encode("utf-8")).hexdigest()
    if len(baseline) != BASELINE_TERM_COUNT or digest != BASELINE_TERMS_SHA256:
        raise AssertionError(
            f"finance baseline changed: count={len(baseline)} sha256={digest}"
        )


def load_floors(path: Path) -> dict[str, float]:
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file, delimiter="\t")
        if reader.fieldnames != ["word", "minimum_score"]:
            raise ValueError(f"invalid finance score floor header: {path}")
        floors: dict[str, float] = {}
        for row in reader:
            word = row["word"]
            score = float(row["minimum_score"])
            if not word or not math.isfinite(score) or word in floors:
                raise ValueError(f"invalid finance score floor: {row}")
            floors[word] = score
        return floors


def write_floors(path: Path, floors: dict[str, float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, delimiter="\t", lineterminator="\n")
        writer.writerow(("word", "minimum_score"))
        for word in sorted(floors):
            writer.writerow((word, f"{floors[word]:.8f}"))


def load_nexaloid(nexaloid_dir: Path):
    python_src = nexaloid_dir / "bindings" / "python" / "src"
    sys.path.insert(0, str(python_src))
    if sys.platform == "win32":
        library = nexaloid_dir / "core" / "zig-out" / "bin" / "nexaloid.dll"
    elif sys.platform == "darwin":
        library = nexaloid_dir / "core" / "zig-out" / "lib" / "libnexaloid.dylib"
    else:
        library = nexaloid_dir / "core" / "zig-out" / "lib" / "libnexaloid.so"
    os.environ["NEXALOID_LIB"] = str(library)

    from nexaloid import Mode, Tokenizer, entity_artifact_path, entity_plugin_path

    return Mode, Tokenizer, entity_artifact_path, entity_plugin_path


def has_full_span(tokens, word: str) -> bool:
    return any(token.text == word and token.start_char == 0 and token.end_char == len(word) for token in tokens)


def segmentation(tokens) -> list[dict[str, str | float]]:
    return [
        {"text": token.text, "source": token.source, "score": round(token.score, 8)}
        for token in tokens
    ]


def diagnostic(word: str, current_score: float, before, after) -> dict:
    competitor = sum(token.score for token in after)
    return {
        "word": word,
        "current_score": round(current_score, 8),
        "best_competing_path_score": round(competitor, 8),
        "minimum_delta": round(competitor - current_score, 8),
        "suggested_absolute_score": round(competitor + SCORE_MARGIN, 8),
        "segmentation_before": segmentation(before),
        "segmentation_after": segmentation(after),
    }


def generate_floors(rows, finance: Path, floor_path: Path, Tokenizer, Mode) -> None:
    floors = load_floors(floor_path)
    base = Tokenizer()
    tokenizer = Tokenizer()
    tokenizer.load_userdict(finance)
    added = 0
    try:
        for word, current_score in sorted(rows, key=lambda item: (len(item[0]), item[0])):
            tokens = tokenizer.tokenize(word, Mode.ACCURATE)
            if has_full_span(tokens, word):
                continue
            item = diagnostic(word, current_score, base.tokenize(word, Mode.ACCURATE), tokens)
            suggested = float(item["suggested_absolute_score"])
            floors[word] = max(floors.get(word, -math.inf), suggested)
            tokenizer.add_word(word, floors[word])
            added += 1
            print(json.dumps(item, ensure_ascii=False, separators=(",", ":")))

        failed = [
            word
            for word, _ in rows
            if not has_full_span(tokenizer.tokenize(word, Mode.ACCURATE), word)
        ]
        if failed:
            raise AssertionError(f"score floor calibration failed: {failed}")
    finally:
        base.close()
        tokenizer.close()
    write_floors(floor_path, floors)
    print(json.dumps({"score_floors": len(floors), "added": added}, separators=(",", ":")))


def check_release(rows, finance: Path, Tokenizer, Mode, entity_plugin_path, entity_artifact_path) -> int:
    base = Tokenizer()
    overlay = Tokenizer()
    overlay.load_userdict(finance)
    combined = Tokenizer()
    combined.load_userdict(finance)
    combined.load_plugin(
        entity_plugin_path(),
        json.dumps({"artifact": str(entity_artifact_path())}),
    )

    failures = regressions = plugin_losses = 0
    try:
        for word, current_score in rows:
            before = base.tokenize(word, Mode.ACCURATE)
            after = overlay.tokenize(word, Mode.ACCURATE)
            search = overlay.tokenize(word, Mode.SEARCH)
            failed = not has_full_span(after, word) or not has_full_span(search, word)
            if failed:
                failures += 1
                regressions += int(has_full_span(before, word))
                print(json.dumps(diagnostic(word, current_score, before, after), ensure_ascii=False, separators=(",", ":")))

            for mode in (Mode.ACCURATE, Mode.SEARCH):
                if not has_full_span(combined.tokenize(word, mode), word):
                    plugin_losses += 1
                    break
    finally:
        base.close()
        overlay.close()
        combined.close()

    summary = {
        "terms": len(rows),
        "failures": failures,
        "base_regressions": regressions,
        "plugin_span_losses": plugin_losses,
    }
    print(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
    return int(any((failures, regressions, plugin_losses)))


def check_bundle(bundle_dir: Path, Tokenizer) -> dict:
    """Load the newest published bundle the way a consumer would.

    The dictionary gate loads the copy bundled inside the Python package, so it never exercises the
    release this repository ships. That is how a bundle carrying an ABI-2 provider sat in
    `releases/2026.12.02` while the core had moved to ABI 4: every gate was green, and
    `load_domain_bundle` on the released directory could not work at all.
    """
    # The manifest must agree with the provider binaries it ships. A published bundle was once
    # edited to claim `plugin_abi: 4` while still carrying an ABI-2 provider: the load then failed
    # for a reason the manifest denied, and a consumer reading only compat would believe it.
    manifest_path = bundle_dir / "release.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        declared = manifest.get("compat", {}).get("plugin_abi")
        contradicting = [
            f"{entry.get('name')} is ABI {entry.get('abi_version')}"
            for entry in manifest.get("plugins", [])
            if declared is not None and entry.get("abi_version") != declared
        ]
        if contradicting:
            return {
                "bundles": 1,
                "failures": 1,
                "detail": f"{bundle_dir.name}: manifest says plugin_abi {declared} but "
                          + "; ".join(contradicting),
            }

    tokenizer = Tokenizer()
    try:
        tokenizer.load_domain_bundle(str(bundle_dir))
        return {"bundles": 1, "failures": 0, "detail": str(bundle_dir.name)}
    except Exception as error:  # noqa: BLE001
        return {"bundles": 1, "failures": 1, "detail": f"{bundle_dir.name}: {str(error)[:200]}"}
    finally:
        tokenizer.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a finance dictionary against Nexaloid before release.")
    parser.add_argument("--finance", type=Path, default=DEFAULT_FINANCE)
    parser.add_argument("--nexaloid-dir", type=Path, default=ROOT.parent / "Nexaloid")
    parser.add_argument("--write-score-floors", type=Path)
    parser.add_argument("--plugin", type=Path, help="explicit entity plugin (.dll/.so) for the span check")
    parser.add_argument("--artifact", type=Path, help="explicit entity artifact for the span check")
    parser.add_argument("--bundle", type=Path, help="load this release bundle the way a consumer would")
    args = parser.parse_args()

    rows = load_finance(args.finance)
    validate_term_set(rows)
    Mode, Tokenizer, entity_artifact_path, entity_plugin_path = load_nexaloid(args.nexaloid_dir)
    if args.write_score_floors is not None:
        generate_floors(rows, args.finance, args.write_score_floors, Tokenizer, Mode)
        return 0
    if args.bundle is not None:
        # The dictionary span gate is its own releasekit step, with the plugin and artifact
        # passed explicitly. This mode answers one question: does the bundle we are about to
        # publish load the way a consumer would? Running the dictionary gate here as well
        # needs a staged native copy that a CI checkout does not have.
        bundle = check_bundle(args.bundle, Tokenizer)
        print(json.dumps({"bundle": bundle}, ensure_ascii=False))
        return 1 if bundle["failures"] else 0

    plugin_locator = (lambda: args.plugin) if args.plugin else entity_plugin_path
    artifact_locator = (lambda: args.artifact) if args.artifact else entity_artifact_path
    return check_release(rows, args.finance, Tokenizer, Mode, plugin_locator, artifact_locator)


if __name__ == "__main__":
    raise SystemExit(main())

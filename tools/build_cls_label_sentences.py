"""Sample labelable sentences from the CLS warehouse, stratified by year and template.

Two passes keep memory flat on a 1.3M-article corpus:

1. collect per-document metadata (id, year, template) and sample document ids
   per (year, template) cell;
2. stream the corpus again and split title/content into sentences for the
   sampled documents only.

Group ids stay tied to the document so entity train/holdout splits remain
group-safe downstream.
"""

from __future__ import annotations

import argparse
import gzip
import json
import random
import re
from pathlib import Path

SENTENCE_BREAK = re.compile(r"(?<=[。！？!?；;])")
HAN_OR_WORD = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fffA-Za-z]")


def open_text(path: Path):
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8")
    return path.open(encoding="utf-8")


def split_sentences(text: str, min_chars: int, max_chars: int) -> list[str]:
    out: list[str] = []
    for piece in SENTENCE_BREAK.split(text):
        sentence = " ".join(piece.split()).strip()
        if min_chars <= len(sentence) <= max_chars and HAN_OR_WORD.search(sentence):
            out.append(sentence)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Build label input from the CLS warehouse.")
    parser.add_argument("--input", type=Path, required=True, help="articles.jsonl(.gz) or cls_news.jsonl")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--per-cell", type=int, default=250, help="documents sampled per (year, template) cell")
    parser.add_argument("--years", default="", help="comma-separated year allow-list")
    parser.add_argument("--include-unknown", action="store_true", help="include articles without a publish year")
    parser.add_argument("--min-chars", type=int, default=8)
    parser.add_argument("--max-chars", type=int, default=120)
    parser.add_argument("--max-sentences-per-doc", type=int, default=3)
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args()

    years_allowed = {item.strip() for item in args.years.split(",") if item.strip()}

    # Pass 1: metadata only.
    cells: dict[tuple[str, str], list[str]] = {}
    with open_text(args.input) as handle:
        for raw in handle:
            if not raw.strip():
                continue
            row = json.loads(raw)
            content = (row.get("content") or "").strip()
            if not content:
                continue
            year = (row.get("published_at") or "")[:4] or "unknown"
            if years_allowed and year not in years_allowed:
                continue
            if year == "unknown" and not args.include_unknown:
                continue
            template = row.get("template") or "unknown"
            cells.setdefault((year, template), []).append(str(row["id"]))

    rng = random.Random(args.seed)
    sampled: dict[str, dict[str, str]] = {}
    per_cell = {}
    for (year, template), ids in sorted(cells.items()):
        take = min(args.per_cell, len(ids))
        chosen = rng.sample(ids, take)
        per_cell[f"{year}:{template}"] = take
        for page_id in chosen:
            sampled[page_id] = {"year": year, "template": template}

    # Pass 2: sentences for sampled documents.
    rows: list[dict] = []
    seen: set[str] = set()
    with open_text(args.input) as handle:
        for raw in handle:
            if not raw.strip():
                continue
            row = json.loads(raw)
            page_id = str(row["id"])
            if page_id not in sampled:
                continue
            doc_sentences = []
            for field in ("title", "content"):
                doc_sentences.extend(
                    split_sentences(str(row.get(field, "")), args.min_chars, args.max_chars)
                )
            emitted = 0
            for sentence in doc_sentences:
                if sentence in seen:
                    continue
                seen.add(sentence)
                rows.append({"id": f"cls:{page_id}", "group_id": f"cls:{page_id}", "text": sentence})
                emitted += 1
                if emitted >= args.max_sentences_per_doc:
                    break

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="\n") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    print(json.dumps({
        "documents": len(sampled),
        "sentences": len(rows),
        "cells": len(per_cell),
        "out": str(args.out),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

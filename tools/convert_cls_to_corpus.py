"""Convert parsed CLS archive pages into the corpus JSONL format.

The downstream analyzer and labeler expect ``title`` / ``content`` /
``source_name`` rows. The parsed archive already carries title and content, so
this step only normalizes fields, drops non-text rows, and deduplicates reposts.

Output is gzip JSONL, one article per line.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
from pathlib import Path

MIN_DEFAULT_CHARS = 20
HAN_RE = re.compile(r"[\u4e00-\u9fff]")


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert parsed CLS JSONL to corpus JSONL.gz.")
    parser.add_argument("--input", type=Path, required=True, help="cls_news.jsonl from parse_cls_news.py")
    parser.add_argument("--out", type=Path, required=True, help="output .jsonl.gz")
    parser.add_argument("--min-chars", type=int, default=MIN_DEFAULT_CHARS)
    parser.add_argument("--years", default="", help="comma-separated year allow-list, e.g. 2019,2020")
    args = parser.parse_args()

    years = {item.strip() for item in args.years.split(",") if item.strip()}
    seen_hashes: set[str] = set()
    written = skipped_short = skipped_dup = skipped_year = skipped_no_text = 0
    year_counts: dict[str, int] = {}

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.input.open(encoding="utf-8") as source, gzip.open(args.out, "wt", encoding="utf-8", newline="\n") as out:
        for raw in source:
            if not raw.strip():
                continue
            row = json.loads(raw)
            year = (row.get("published_at") or "")[:4]
            if years and year not in years:
                skipped_year += 1
                continue
            content = (row.get("content") or "").strip()
            title = (row.get("title") or "").strip()
            if len(content) < args.min_chars or not HAN_RE.search(content):
                skipped_short += 1
                continue
            digest = row.get("content_sha1") or ""
            if digest:
                if digest in seen_hashes:
                    skipped_dup += 1
                    continue
                seen_hashes.add(digest)
            if not title:
                skipped_no_text += 1
            payload = {
                "source_name": "cls_archive",
                "external_id": row["id"],
                "title": title,
                "content": content,
                "published_at": row.get("published_at") or "",
                "author": row.get("author") or "",
                "source": row.get("source") or "",
                "template": row.get("template") or "",
                "url": row.get("url") or "",
            }
            out.write(json.dumps(payload, ensure_ascii=False) + "\n")
            written += 1
            year_counts[year] = year_counts.get(year, 0) + 1

    print(json.dumps({
        "written": written,
        "skipped_short": skipped_short,
        "skipped_duplicate": skipped_dup,
        "skipped_year": skipped_year,
        "skipped_no_title": skipped_no_text,
        "years": dict(sorted(year_counts.items())),
        "out": str(args.out),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Build the CLS text warehouse: canonical JSONL + SQLite full-text index.

Cleaning policy is deliberately conservative: only HTML residue, control
characters and redundant whitespace are removed. Boilerplate such as
``财联社X月X日讯`` is *kept* and flagged instead, so downstream stages can
choose to filter without the warehouse having destroyed information.

Outputs (under --out-root):

  parsed/articles.jsonl.gz    one JSON record per article, ordered by page id
  index/cls.db                SQLite: articles + FTS5 trigram index
  manifests/warehouse.manifest.json
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import unicodedata
from collections import Counter
from pathlib import Path

INVISIBLE = {"\u200b", "\u200c", "\u200d", "\u2060", "\ufeff"}
SPACE_LIKE = {"\u00a0", "\u3000"}
CLS_PREFIX = re.compile(r"^财联社[\d一二三四五六七八九十]+月[\d一二三四五六七八九十]+日[讯电]")
BYLINE_BRACKET = re.compile(r"^(【财联社】|（记者|\(记者)")
DISCLAIMER = re.compile(r"(免责声明|风险提示|不构成投资建议|据此操作)")
EDITOR_TAIL = re.compile(r"(责任编辑|编辑|校对)\s*[：:]")
MULTI_SPACE = re.compile(r"[ \t]{2,}")
MULTI_NEWLINE = re.compile(r"\n{3,}")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def clean_conservative(text: str) -> tuple[str, int]:
    """Return (cleaned, removed_char_count). Only whitespace/invisible chars go."""
    original_len = len(text)
    out_chars = []
    for char in text:
        if char in INVISIBLE:
            continue
        if char in SPACE_LIKE:
            out_chars.append(" ")
            continue
        if char in "\r\n\t":
            out_chars.append("\n" if char == "\r" else char)
            continue
        if unicodedata.category(char) == "Cc":
            continue
        out_chars.append(char)
    text = "".join(out_chars)
    lines = [MULTI_SPACE.sub(" ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = MULTI_NEWLINE.sub("\n\n", text).strip()
    # \r\n may have become \n\n; collapse again after trimming.
    text = MULTI_NEWLINE.sub("\n\n", text).strip()
    return text, original_len - len(text)


def flags_for(content: str) -> list[str]:
    flags = []
    if CLS_PREFIX.search(content):
        flags.append("cls_prefix")
    if BYLINE_BRACKET.search(content):
        flags.append("byline_bracket")
    if DISCLAIMER.search(content):
        flags.append("disclaimer")
    if EDITOR_TAIL.search(content):
        flags.append("editor_tail")
    return flags


def sqlite_schema(con: sqlite3.Connection) -> None:
    con.executescript(
        """
        PRAGMA journal_mode=OFF;
        PRAGMA synchronous=OFF;
        PRAGMA temp_store=MEMORY;
        CREATE TABLE articles (
            rowid INTEGER PRIMARY KEY,
            id TEXT UNIQUE NOT NULL,
            url TEXT,
            template TEXT,
            title TEXT,
            published_at TEXT,
            year INTEGER,
            author TEXT,
            source TEXT,
            chars INTEGER,
            content TEXT
        );
        CREATE TABLE cleaning (
            id TEXT PRIMARY KEY,
            removed_chars INTEGER,
            flags TEXT
        );
        """
    )


def build_fts_only(db_path: Path) -> int:
    """Build the trigram index on an existing database; safe to retry."""
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA temp_store=FILE")
    con.execute("PRAGMA cache_size=-64000")
    started = time.time()
    con.execute("DROP TABLE IF EXISTS articles_fts")
    con.execute(
        "CREATE VIRTUAL TABLE articles_fts USING fts5(title, content, content='articles', "
        "content_rowid='rowid', tokenize='trigram')"
    )
    con.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
    con.commit()
    con.execute("PRAGMA optimize")
    con.close()
    print(json.dumps({
        "fts": "ok",
        "rows": sqlite3.connect(db_path).execute("SELECT COUNT(*) FROM articles").fetchone()[0],
        "elapsed_seconds": round(time.time() - started, 1),
        "bytes": db_path.stat().st_size,
    }, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the CLS warehouse from parsed pages.")
    parser.add_argument("--input", type=Path, help="cls_news.jsonl from parse_cls_news.py")
    parser.add_argument("--out-root", type=Path, default=Path(r"F:\Data\CLS"))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--skip-fts", action="store_true", help="build data only; index later with --fts-only")
    parser.add_argument("--fts-only", action="store_true", help="only build the FTS index on an existing database")
    parser.add_argument("--db", type=Path, help="database path for --fts-only")
    args = parser.parse_args()

    if args.fts_only:
        return build_fts_only(args.db or (args.out_root / "index" / "cls.db"))
    if args.input is None:
        parser.error("--input is required unless --fts-only is given")

    articles_path = args.out_root / "parsed" / "articles.jsonl.gz"
    db_path = args.out_root / "index" / "cls.db"
    manifest_path = args.out_root / "manifests" / "warehouse.manifest.json"
    for path in (articles_path, db_path, manifest_path):
        path.parent.mkdir(parents=True, exist_ok=True)
    # SQLite + FTS does heavy random writes; building on a rotating disk is
    # several times slower, so build on the system temp volume and move after.
    db_build = Path(tempfile.gettempdir()) / f"cls_warehouse_{os.getpid()}.db"
    for stale in (db_build, db_path):
        if stale.exists():
            stale.unlink()

    con = sqlite3.connect(db_build)
    sqlite_schema(con)

    stats = Counter()
    year_counts: Counter = Counter()
    template_counts: Counter = Counter()
    flag_counts: Counter = Counter()
    seen_ids: set[str] = set()
    total_removed = 0
    batch: list[tuple] = []
    batch_meta: list[tuple] = []
    started = time.time()

    def flush() -> None:
        nonlocal batch, batch_meta
        con.executemany(
            "INSERT OR IGNORE INTO articles(id,url,template,title,published_at,year,author,source,chars,content) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            batch,
        )
        con.executemany("INSERT OR IGNORE INTO cleaning(id,removed_chars,flags) VALUES (?,?,?)", batch_meta)
        batch = []
        batch_meta = []

    with args.input.open(encoding="utf-8") as source, gzip.open(
        articles_path, "wt", encoding="utf-8", newline="\n"
    ) as out:
        for raw in source:
            if not raw.strip():
                continue
            if args.limit and stats["written"] >= args.limit:
                break
            row = json.loads(raw)
            page_id = str(row["id"])
            if page_id in seen_ids:
                stats["duplicate_id"] += 1
                continue
            seen_ids.add(page_id)
            content_raw = row.get("content") or ""
            content, removed = clean_conservative(content_raw)
            if not content:
                stats["empty_after_clean"] += 1
                continue
            total_removed += removed
            published = row.get("published_at") or ""
            year = int(published[:4]) if published[:4].isdigit() else 0
            flags = flags_for(content)
            record = {
                "id": page_id,
                "url": row.get("url") or "",
                "template": row.get("template") or "",
                "title": row.get("title") or "",
                "published_at": published,
                "year": year,
                "author": row.get("author") or "",
                "source": row.get("source") or "",
                "content_raw": content_raw,
                "content": content,
                "chars_raw": len(content_raw),
                "chars": len(content),
                "removed_chars": removed,
                "flags": flags,
            }
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            batch.append(
                (page_id, record["url"], record["template"], record["title"], published,
                 year, record["author"], record["source"], len(content), content)
            )
            batch_meta.append((page_id, removed, ",".join(flags)))
            stats["written"] += 1
            year_counts[str(year) if year else "unknown"] += 1
            template_counts[record["template"]] += 1
            for flag in flags:
                flag_counts[flag] += 1
            if len(batch) >= 1000:
                flush()
                if stats["written"] % 50000 == 0:
                    print(f"progress\t{stats['written']}\telapsed={time.time() - started:.0f}s", flush=True)
        flush()
    con.commit()

    fts_status = "skipped"
    if not args.skip_fts:
        print("building FTS index...", flush=True)
        try:
            con.execute("PRAGMA temp_store=FILE")
            con.execute("PRAGMA cache_size=-64000")
            con.execute(
                "CREATE VIRTUAL TABLE articles_fts USING fts5(title, content, content='articles', "
                "content_rowid='rowid', tokenize='trigram')"
            )
            con.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
            con.commit()
            fts_status = "ok"
        except Exception as exc:  # keep the base database even if indexing fails
            fts_status = f"failed: {type(exc).__name__}: {exc}"
            print(fts_status, flush=True)
    con.execute("PRAGMA optimize")
    con.close()
    shutil.move(str(db_build), str(db_path))

    manifest = {
        "schema": "nexaloid.cls_warehouse.v1",
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "cleaning": {
            "policy": "conservative",
            "removed": "html residue, control chars, invisible chars, redundant whitespace only",
            "boilerplate": "kept and flagged (cls_prefix/byline_bracket/disclaimer/editor_tail)",
        },
        "source": {"path": str(args.input), "sha256": sha256_file(args.input)},
        "outputs": {
            "articles": {"path": str(articles_path), "sha256": sha256_file(articles_path), "rows": stats["written"]},
            "sqlite": {"path": str(db_path), "sha256": sha256_file(db_path), "bytes": db_path.stat().st_size},
        },
        "fts": {"status": fts_status, "tokenizer": "trigram"},
        "stats": {
            "rows": stats["written"],
            "duplicate_id": stats["duplicate_id"],
            "empty_after_clean": stats["empty_after_clean"],
            "removed_chars_total": total_removed,
            "templates": dict(template_counts),
            "years": dict(sorted(year_counts.items())),
            "flags": dict(flag_counts),
            "elapsed_seconds": round(time.time() - started, 1),
        },
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest["stats"], ensure_ascii=False))
    print(f"articles\t{articles_path}")
    print(f"sqlite\t{db_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

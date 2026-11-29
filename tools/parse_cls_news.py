"""Parse CLS (财联社) historical news pages into structured JSONL.

The archive is a flat tree of ``page_<id>.html`` files saved from the site.
Two server-rendered templates exist and both must be handled:

- article   : ``div.detail-content``, title in ``div.detail-title-content``,
              time/author in the row right before the body, ``pre.detail-brief``.
- telegraph : ``div.detail-telegraph-content``, title in ``div.detail-header``,
              time in ``div.detail-time``.

Output is one JSON object per article, ordered by numeric page id. Files that
cannot be read (still being extracted / locked) or that use an unknown template
are recorded in the failure report instead of being silently dropped.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import re
import sys
import time
from pathlib import Path
from xml.sax.saxutils import unescape

import lxml.html
from lxml import etree

PAGE_RE = re.compile(r"^page_(\d+)\.html?$", re.IGNORECASE)
TIME_RE = re.compile(
    r"(20\d{2})[-年/](\d{1,2})[-月/](\d{1,2})日?\s*(\d{1,2}):(\d{2})(?::(\d{2}))?"
)
AUTHOR_RE = re.compile(r"([^|<>]{2,24})\|财联社")
WHITESPACE_RE = re.compile(r"[ \t\u3000]+")
BLANK_LINES_RE = re.compile(r"\n{2,}")


def sha1_text(text: str) -> str:
    import hashlib

    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def decode_page(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gb18030", errors="replace")


def clean_line(text: str) -> str:
    text = unescape(text or "")
    text = text.replace("\xa0", " ").replace("\u200b", "")
    return WHITESPACE_RE.sub(" ", text).strip()


def node_text(node) -> str:
    """Text of a content node with paragraph and <br> structure preserved."""
    for bad in node.xpath(".//script|.//style|.//noscript"):
        bad.drop_tree()
    for br in node.xpath(".//br"):
        br.tail = "\n" + (br.tail or "")
    paragraphs = node.xpath(".//p")
    if paragraphs:
        lines = [clean_line(p.text_content()) for p in paragraphs]
    else:
        lines = [clean_line(node.text_content())]
    body = "\n".join(line for line in lines if line)
    return BLANK_LINES_RE.sub("\n", body).strip()


def first_node_text(tree, classes: tuple[str, ...]) -> str:
    for cls in classes:
        found = tree.xpath(f'.//*[contains(concat(" ", normalize-space(@class), " "), " {cls} ")]')
        for node in found:
            text = clean_line(node.text_content())
            if text:
                return text
    return ""


def content_node(tree):
    for cls in ("detail-content", "detail-telegraph-content"):
        found = tree.xpath(f'.//*[contains(concat(" ", normalize-space(@class), " "), " {cls} ")]')
        if found:
            return found[0], ("article" if cls == "detail-content" else "telegraph")
    return None, "unknown"


def parse_time(text: str) -> str | None:
    match = TIME_RE.search(text or "")
    if not match:
        return None
    year, month, day, hour, minute = (int(match.group(i)) for i in range(1, 6))
    second = int(match.group(6) or 0)
    try:
        from datetime import datetime

        return datetime(year, month, day, hour, minute, second).isoformat()
    except ValueError:
        return None


def byline_nodes(tree):
    """Return (author, source) from the row that holds the publish time."""
    for node in tree.xpath('.//div[contains(concat(" ", normalize-space(@class), " "), " m-r-10 ")]'):
        if not TIME_RE.search(node.text_content() or ""):
            continue
        parent = node.getparent()
        if parent is None:
            continue
        source = ""
        for sibling in parent.xpath('./div[contains(concat(" ", normalize-space(@class), " "), " f-l ")]'):
            if sibling is node:
                continue
            source = clean_line(sibling.text_content())
            break
        if source:
            if "|" in source:
                author, _, media = source.partition("|")
                return clean_line(author), clean_line(media)
            return "", source
    # Telegraph pages keep the time in div.detail-time and usually have no byline.
    for node in tree.xpath('.//*[contains(concat(" ", normalize-space(@class), " "), " detail-time ")]'):
        text = clean_line(node.text_content())
        match = AUTHOR_RE.search(text)
        if match:
            return clean_line(match.group(1)), "财联社"
    return "", ""


def parse_page(path: Path) -> dict:
    raw = path.read_bytes()
    if b"</html>" not in raw[-2048:].lower():
        return {"ok": False, "reason": "truncated", "id": path.stem}
    text = decode_page(raw)
    tree = lxml.html.fromstring(text)
    node, template = content_node(tree)
    if node is None:
        return {"ok": False, "reason": "unknown_template", "id": path.stem, "title": first_node_text(tree, ("detail-header",))}

    match = PAGE_RE.match(path.name)
    page_id = match.group(1) if match else path.stem
    content = node_text(node)
    title = first_node_text(tree, ("detail-header", "detail-title-content"))
    if not title:
        title_node = tree.xpath("//title")
        title = clean_line(title_node[0].text_content()) if title_node else ""

    # The publish time sits just above the body in both templates; the body
    # itself may contain dates, so cut the prefix at the content container.
    marker = "detail-telegraph-content" if template == "telegraph" else "detail-content"
    marker_index = text.find(marker)
    prefix = text[:marker_index] if marker_index > 0 else text
    window = prefix[-6000:]
    published_at = parse_time(window)
    author, source = byline_nodes(tree)

    brief = first_node_text(tree, ("detail-brief",))
    images = [
        img.get("src", "")
        for img in node.xpath(".//img[@src]")
        if img.get("src", "").startswith("http")
    ][:20]

    return {
        "ok": True,
        "id": page_id,
        "template": template,
        "title": title,
        "published_at": published_at,
        "author": author,
        "source": source,
        "brief": brief,
        "content": content,
        "content_chars": len(content),
        "images": images,
        "url": f"https://www.cls.cn/detail/{page_id}",
        "source_file": str(path.name),
        "content_sha1": sha1_text(content) if content else "",
    }


def parse_with_retries(path_str: str, retries: int = 2) -> dict:
    path = Path(path_str)
    last_error = ""
    for attempt in range(retries + 1):
        try:
            return parse_page(path)
        except (OSError, etree.ParserError, ValueError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < retries:
                time.sleep(0.2 * (attempt + 1))
    return {"ok": False, "reason": "read_error", "id": path.stem, "error": last_error}


def collect_pages(root: Path) -> list[Path]:
    pages: list[Path] = []
    for path in root.rglob("page_*.html"):
        if PAGE_RE.match(path.name):
            pages.append(path)
    pages.sort(key=lambda p: int(PAGE_RE.match(p.name).group(1)))
    return pages


def main() -> int:
    parser = argparse.ArgumentParser(description="Parse CLS historical news HTML pages.")
    parser.add_argument("--root", type=Path, default=Path(r"F:\数据\财联社历史新闻"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--failures", type=Path)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 1))
    parser.add_argument("--keep-empty", action="store_true", help="keep pages whose body is empty")
    args = parser.parse_args()

    pages = collect_pages(args.root)
    if args.limit:
        pages = pages[: args.limit]
    print(f"pages\t{len(pages)}", flush=True)
    if not pages:
        return 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    failures: list[dict] = []
    stats = {
        "pages": 0,
        "written": 0,
        "article": 0,
        "telegraph": 0,
        "unknown_template": 0,
        "truncated": 0,
        "read_error": 0,
        "empty_content": 0,
        "missing_time": 0,
        "duplicate_id": 0,
        "total_chars": 0,
    }
    seen_ids: set[str] = set()

    started = time.time()
    with args.out.open("w", encoding="utf-8", newline="\n") as out:
        with mp.Pool(args.workers) as pool:
            for result in pool.imap(parse_with_retries, (str(p) for p in pages), chunksize=64):
                stats["pages"] += 1
                if stats["pages"] % 5000 == 0:
                    print(
                        f"progress\t{stats['pages']}\twritten={stats['written']}\t"
                        f"elapsed={time.time() - started:.0f}s",
                        flush=True,
                    )
                if not result["ok"]:
                    stats[result["reason"]] = stats.get(result["reason"], 0) + 1
                    failures.append(result)
                    continue
                if result["id"] in seen_ids:
                    stats["duplicate_id"] += 1
                    continue
                if not result["content"] and not args.keep_empty:
                    stats["empty_content"] += 1
                    failures.append(
                        {"ok": False, "reason": "empty_content", "id": result["id"], "template": result["template"], "title": result["title"]}
                    )
                    continue
                seen_ids.add(result["id"])
                stats["written"] += 1
                stats[result["template"]] = stats.get(result["template"], 0) + 1
                stats["total_chars"] += result["content_chars"]
                if not result["published_at"]:
                    stats["missing_time"] += 1
                out.write(json.dumps(result, ensure_ascii=False) + "\n")

    stats["elapsed_seconds"] = round(time.time() - started, 1)
    if args.failures:
        args.failures.parent.mkdir(parents=True, exist_ok=True)
        args.failures.write_text(
            json.dumps({"stats": stats, "failures": failures[:5000], "failure_count": len(failures)},
                       ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(json.dumps(stats, ensure_ascii=False))
    return 0 if stats["written"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

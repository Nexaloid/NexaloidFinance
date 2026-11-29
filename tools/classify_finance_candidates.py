"""Classify finance expansion candidates with the workspace LLM gateway.

Reads the review worksheet produced by ``build_finance_expansion_candidates.py``
and asks the model to label each candidate as:

- TERM    : finance/economics term that belongs in the tokenizer dictionary
- ENTITY  : proper name (organization, company, product, index)
- PHRASE  : sentence-level collocation or verb-object fragment, not a word
- PERSON  : personal name
- NOISE   : segmentation artefact, numeral/punctuation fragment, meaningless join

The label is a proposal for human review, never an automatic inclusion.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

try:  # local convenience: non-empty workspace-root .env values win
    from dotenv import dotenv_values as _dotenv_values
    from dotenv import find_dotenv as _find_dotenv

    _env_path = _find_dotenv(usecwd=True)
    if _env_path:
        for _key, _value in _dotenv_values(_env_path).items():
            if _value:
                os.environ[_key] = _value
except ImportError:  # pragma: no cover - python-dotenv is optional
    pass


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "data" / "reviewed" / "finance_expansion_round1.tsv"
DEFAULT_OUTPUT = ROOT / "data" / "reviewed" / "finance_expansion_classified.tsv"
LABELS = ("TERM", "ENTITY", "PHRASE", "PERSON", "NOISE")
USER_AGENT = os.environ.get("LLM_USER_AGENT", "nexaloid-data-pipeline/1.0")
SESSION_ID = os.environ.get("LLM_SESSION_ID") or f"ses_nexaloid_{uuid.uuid4().hex[:12]}"

PROMPT_HEADER = (
    "你是中文金融分词词典的审词员。输入是候选词及语料证据（documents = 出现的新闻篇数）。\n"
    "为每个候选分类：\n"
    "TERM = 金融/经济/会计/保险/证券领域术语，或行业惯用的固定搭配（如 科创板、总股本、募集资金、涨超）\n"
    "ENTITY = 专有名词：机构、公司、产品、指数、人名以外的命名实体（如 财联社、阿斯麦、标普500）\n"
    "PHRASE = 句子级搭配或动宾/状中碎片，不是词（如 公告称、数据显示、同比增长、至美元）\n"
    "PERSON = 人名（如 沃什、邹澜、默茨）\n"
    "NOISE = 分词错误、数字或标点碎片、无明显语义的组合\n"
    "只输出合法 JSON：{\"rows\":[{\"word\":\"...\",\"label\":\"TERM\",\"note\":\"不超过8字的理由\"}]}\n"
    "必须覆盖全部输入词且不重复，不得遗漏或新增。\n"
    "候选："
)


def call_llm(api_key: str, base_url: str, model: str, prompt_text: str, temperature: float = 0.0) -> dict:
    base_url = base_url.rstrip("/")
    body = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt_text}],
            "response_format": {"type": "json_object"},
            "thinking": {"type": "disabled"},
            "temperature": temperature,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
            "x-opencode-session": SESSION_ID,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise SystemExit(f"llm_http_error\t{exc.code}\t{detail[:500]}") from exc
    return json.loads(payload["choices"][0]["message"]["content"])


def load_candidates(path: Path, max_priority: int, limit: int) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        rows = [row for row in csv.DictReader(file, delimiter="\t") if row["word"]]
    rows = [row for row in rows if int(row.get("priority") or 3) <= max_priority]
    rows.sort(key=lambda row: (-int(row["documents"]), row["word"]))
    return rows[:limit] if limit else rows


def chunk(items: list[dict[str, str]], size: int):
    for start in range(0, len(items), size):
        yield items[start : start + size]


def main() -> int:
    parser = argparse.ArgumentParser(description="Classify finance expansion candidates.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--max-priority", type=int, default=2)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--batch-size", type=int, default=80)
    parser.add_argument("--retries", type=int, default=4)
    parser.add_argument("--batch-delay", type=float, default=1.0)
    parser.add_argument("--base-url", default=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"))
    parser.add_argument("--model", default=os.environ.get("DEEPSEEK_MODEL", "deepseek-v4-flash"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    candidates = load_candidates(args.input, args.max_priority, args.limit)
    if not candidates:
        raise SystemExit("no candidates selected")
    print(f"candidates\t{len(candidates)}")

    if args.dry_run:
        print(f"batches\t{(len(candidates) + args.batch_size - 1) // args.batch_size}")
        return 0

    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise SystemExit("DEEPSEEK_API_KEY not set")

    results: dict[str, tuple[str, str]] = {}
    for index, batch in enumerate(chunk(candidates, args.batch_size), 1):
        listing = [
            {"word": row["word"], "documents": int(row["documents"]), "pools": row["pools"]}
            for row in batch
        ]
        prompt_text = PROMPT_HEADER + json.dumps(listing, ensure_ascii=False)
        payload = None
        for attempt in range(args.retries + 1):
            try:
                payload = call_llm(api_key, args.base_url, args.model, prompt_text)
                break
            except SystemExit as exc:
                if attempt >= args.retries:
                    raise
                wait = min(180, 15 * (2 ** attempt))
                print(f"retry\t{index}\t{attempt + 1}\twait={wait}s\t{str(exc)[:120]}")
                time.sleep(wait)
        if payload is None:
            raise SystemExit("classification failed")
        returned = payload.get("rows") or []
        expected = {row["word"] for row in batch}
        seen: set[str] = set()
        for item in returned:
            word = str(item.get("word", "")).strip()
            label = str(item.get("label", "")).strip().upper()
            note = str(item.get("note", "")).strip()
            if word not in expected or label not in LABELS or word in seen:
                continue
            seen.add(word)
            results[word] = (label, note[:40])
        missing = expected - seen
        print(f"batch\t{index}\treturned={len(seen)}\tmissing={len(missing)}")
        for word in sorted(missing):
            results[word] = ("UNLABELED", "")
        if args.batch_delay:
            time.sleep(args.batch_delay)

    merged: dict[str, dict[str, str]] = {}
    for row in candidates:
        base = dict(row)
        label, note = results.get(row["word"], ("UNLABELED", ""))
        base["label"] = label
        base["model_note"] = note
        merged[row["word"]] = base

    fieldnames = [
        "word",
        "label",
        "model_note",
        "pools",
        "occurrences",
        "documents",
        "pmi",
        "split",
        "in_base_dict",
        "has_finance_anchor",
        "priority",
        "decision",
        "note",
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="\n") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for row in merged.values():
            writer.writerow({key: row.get(key, "") for key in fieldnames})

    counts: dict[str, int] = {}
    for label, _ in results.values():
        counts[label] = counts.get(label, 0) + 1
    print(json.dumps({"classified": len(results), "labels": counts, "out": str(args.out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Baseline corpus analysis for the finance tokenizer.

Answers the questions a release gate cannot:

1. How much of real finance news does the current dictionary cover, and how
   often does the tokenizer fall back to unknown/single-character tokens?
2. Which unknown spans does it emit?
3. Which adjacent-token compounds are split today and behave like real terms
   (PMI-filtered bigram discovery, the classic new-word signal)?
4. Which previously rejected finance candidates are empirically present in
   production news and should be re-evaluated for inclusion?

The tool never modifies dictionary releases. Reports land in
``data/derived/finance_corpus/`` (gitignored).
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

try:
    import ahocorasick
except ImportError:  # pragma: no cover - operator hint
    raise SystemExit("pyahocorasick is required: python -m pip install pyahocorasick")

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CORPUS = [
    Path(
        r"E:\Finowth\FinowthNexaloid\state\regression"
        r"\entity-finance-news-20260714T163347Z_20260715T163347Z.jsonl.gz"
    )
]
DEFAULT_FINANCE = ROOT / "data" / "releases" / "domain_dicts" / "finance.tsv"
DEFAULT_REJECTS = ROOT / "data" / "releases" / "domain_dicts" / "finance.rejects.tsv"
DEFAULT_OUT_DIR = ROOT / "data" / "derived" / "finance_corpus"

SENTENCE_BREAK = re.compile(r"(?<=[。！？!?；;])")
HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
HAN_ONLY = re.compile(r"^[\u3400-\u4dbf\u4e00-\u9fff]+$")
MAX_SENTENCE_CHARS = 300
MIN_CANDIDATE_CHARS = 2
MAX_CANDIDATE_CHARS = 12
# Characters that signal dates, quantities or boilerplate rather than terms.
DATE_OR_QUANTITY_CHARS = set("年月日时分秒点万亿千")
# Function-word parts: their joins are phrase fragments, never dictionary terms.
STOP_PARTS = set(
    "的 是 在 和 与 将 为 等 对 上 中 于 称 该 有 不 也 都 就 而 及 或 被 把 从 到 以 其 这 那 个 "
    "月 日 年 时 点 分 秒 万 亿 千 元 只 家 名 位 起 次 项 内 外 前 后 已 未 仍 再 更 最 很 较 "
    "会 能 可 应 需 要 让 使 由 因 所 而 且 但 却 则 若 如 按 据 经 向 往 自 从".split()
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_nexaloid(nexaloid_dir: Path):
    python_src = nexaloid_dir / "bindings" / "python" / "src"
    sys.path.insert(0, str(python_src))
    if sys.platform == "win32":
        library = nexaloid_dir / "core" / "zig-out" / "bin" / "nexaloid.dll"
    elif sys.platform == "darwin":
        library = nexaloid_dir / "core" / "zig-out" / "lib" / "libnexaloid.dylib"
    else:
        library = nexaloid_dir / "core" / "zig-out" / "lib" / "libnexaloid.so"
    os.environ.setdefault("NEXALOID_LIB", str(library))

    from nexaloid import Mode, Tokenizer  # noqa: PLC0415

    return Mode, Tokenizer


def load_finance_terms(path: Path) -> list[str]:
    terms: list[str] = []
    with path.open(encoding="utf-8", newline="") as file:
        for row in csv.reader(file, delimiter="\t"):
            if not row or row[0].startswith("#"):
                continue
            terms.append(row[0])
    return terms


def load_rejects(path: Path) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file, delimiter="\t")
        for row in reader:
            word = row.get("word", "")
            if word:
                rows.append((word, row.get("reason", "")))
    return rows


def load_base_words(nexaloid_dir: Path) -> set[str]:
    path = nexaloid_dir / "data" / "dict" / "nexaloid.tsv"
    words: set[str] = set()
    if not path.is_file():
        return words
    with path.open(encoding="utf-8") as file:
        for line in file:
            if not line or line[0] == "#":
                continue
            word = line.split("\t", 1)[0]
            if word:
                words.add(word)
    return words


def iter_documents(paths: list[Path], max_docs: int):
    seen = 0
    for path in paths:
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt", encoding="utf-8") as file:
            for raw in file:
                yield json.loads(raw)
                seen += 1
                if max_docs and seen >= max_docs:
                    return


def split_sentences(text: str) -> list[str]:
    sentences: list[str] = []
    for piece in SENTENCE_BREAK.split(text):
        piece = piece.strip()
        if not piece:
            continue
        for start in range(0, len(piece), MAX_SENTENCE_CHARS):
            chunk = piece[start : start + MAX_SENTENCE_CHARS].strip()
            if chunk:
                sentences.append(chunk)
    return sentences


def build_automaton(words: list[str]):
    automaton = ahocorasick.Automaton()
    added = 0
    for word in words:
        if not word or word in automaton:
            continue
        automaton.add_word(word, word)
        added += 1
    if not added:
        return None
    automaton.make_automaton()
    return automaton


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze finance news coverage and candidate terms.")
    parser.add_argument("--corpus", type=Path, action="append", default=None)
    parser.add_argument("--finance", type=Path, default=DEFAULT_FINANCE)
    parser.add_argument("--rejects", type=Path, default=DEFAULT_REJECTS)
    parser.add_argument("--nexaloid-dir", type=Path, default=ROOT.parent / "Nexaloid")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--max-docs", type=int, default=0)
    parser.add_argument("--min-doc-freq", type=int, default=2)
    parser.add_argument("--min-pair-occ", type=int, default=3)
    parser.add_argument("--min-pmi", type=float, default=2.0)
    parser.add_argument("--entity-plugin", action="store_true")
    args = parser.parse_args()

    corpus_paths = args.corpus or DEFAULT_CORPUS
    for path in corpus_paths:
        if not path.is_file():
            raise FileNotFoundError(path)

    Mode, Tokenizer = load_nexaloid(args.nexaloid_dir)
    finance_terms = load_finance_terms(args.finance)
    rejects = load_rejects(args.rejects)
    reject_reason = dict(rejects)
    base_words = load_base_words(args.nexaloid_dir)
    dict_words = base_words | set(finance_terms)

    finance_ac = build_automaton(finance_terms)
    reject_words = [
        word for word, _ in rejects if MIN_CANDIDATE_CHARS <= len(word) <= MAX_CANDIDATE_CHARS
    ]
    reject_ac = build_automaton(reject_words)

    finance_docs: Counter[str] = Counter()
    finance_hits: Counter[str] = Counter()
    reject_docs: Counter[str] = Counter()
    reject_hits: Counter[str] = Counter()
    by_source: dict[str, Counter] = defaultdict(Counter)
    totals: Counter = Counter()
    unknown_spans: Counter[str] = Counter()
    unknown_span_docs: Counter[str] = Counter()
    unknown_examples: dict[str, list[str]] = defaultdict(list)
    pair_occ: Counter[str] = Counter()
    pair_docs: Counter[str] = Counter()
    pair_split: dict[str, tuple[str, str]] = {}
    pair_examples: dict[str, list[str]] = defaultdict(list)
    han_unigrams: Counter[str] = Counter()
    documents = 0

    tokenizer = Tokenizer()
    tokenizer.load_userdict(args.finance)
    if args.entity_plugin:
        from nexaloid import entity_artifact_path, entity_plugin_path  # noqa: PLC0415

        tokenizer.load_plugin(
            entity_plugin_path(),
            json.dumps({"artifact": str(entity_artifact_path())}),
        )

    def analyze_sentence(sentence: str, source_name: str, doc_spans: set[str], doc_pairs: set[str]) -> None:
        tokens = tokenizer.tokenize(sentence, Mode.ACCURATE)
        stats = by_source[source_name]
        stats["sentences"] += 1
        stats["chars"] += len(sentence)
        stats["tokens"] += len(tokens)
        totals["sentences"] += 1
        totals["chars"] += len(sentence)
        totals["tokens"] += len(tokens)

        def record_span(span: str) -> None:
            unknown_spans[span] += 1
            doc_spans.add(span)
            if len(unknown_examples[span]) < 2:
                unknown_examples[span].append(sentence[:80])

        current: list[str] = []
        han_tokens: list[str] = []
        for token in tokens:
            text = token.text
            stats[f"source:{token.source}"] += 1
            totals[f"source:{token.source}"] += 1
            if HAN.search(text):
                han_tokens.append(text)
                han_unigrams[text] += 1
                stats["han_tokens"] += 1
                totals["han_tokens"] += 1
                if len(text) == 1:
                    stats["han_single_char_tokens"] += 1
                    totals["han_single_char_tokens"] += 1
            if token.source == "unknown":
                stats["unknown_tokens"] += 1
                totals["unknown_tokens"] += 1
                if HAN.search(text):
                    stats["unknown_han_tokens"] += 1
                    totals["unknown_han_tokens"] += 1
                current.append(text)
                continue
            if current:
                span = "".join(current)
                current = []
                if HAN_ONLY.match(span) and MIN_CANDIDATE_CHARS <= len(span) <= MAX_CANDIDATE_CHARS:
                    record_span(span)
        if current:
            span = "".join(current)
            if HAN_ONLY.match(span) and MIN_CANDIDATE_CHARS <= len(span) <= MAX_CANDIDATE_CHARS:
                record_span(span)

        # Split-compound discovery: adjacent Han tokens whose join is not a known word.
        for left, right in zip(han_tokens, han_tokens[1:]):
            if len(left) > 4 or len(right) > 4:
                continue
            if left in STOP_PARTS or right in STOP_PARTS:
                continue
            candidate = left + right
            if not (MIN_CANDIDATE_CHARS <= len(candidate) <= 8):
                continue
            if candidate in dict_words:
                continue
            if DATE_OR_QUANTITY_CHARS & set(candidate):
                continue
            pair_occ[candidate] += 1
            doc_pairs.add(candidate)
            if candidate not in pair_split:
                pair_split[candidate] = (left, right)
            if len(pair_examples[candidate]) < 2:
                pair_examples[candidate].append(f"{left}|{right} @ {sentence[:60]}")

    try:
        for row in iter_documents(corpus_paths, args.max_docs):
            documents += 1
            totals["documents"] += 1
            source_name = str(row.get("source_name", "unknown"))
            by_source[source_name]["documents"] += 1
            text_parts = [str(row.get("title", "")), str(row.get("content", ""))]
            full_text = "\n".join(part for part in text_parts if part)

            for _, word in finance_ac.iter(full_text):
                finance_hits[word] += 1
                finance_docs[word] += 1
            if reject_ac is not None:
                for _, word in reject_ac.iter(full_text):
                    reject_hits[word] += 1
                    reject_docs[word] += 1

            doc_spans: set[str] = set()
            doc_pairs: set[str] = set()
            for part in text_parts:
                for sentence in split_sentences(part):
                    analyze_sentence(sentence, source_name, doc_spans, doc_pairs)
            for span in doc_spans:
                unknown_span_docs[span] += 1
            for pair in doc_pairs:
                pair_docs[pair] += 1
    finally:
        tokenizer.close()

    args.out_dir.mkdir(parents=True, exist_ok=True)

    unknown_rows = [
        (span, count, unknown_span_docs.get(span, 0))
        for span, count in unknown_spans.items()
        if unknown_span_docs.get(span, 0) >= args.min_doc_freq
    ]
    unknown_rows.sort(key=lambda item: (-item[2], -item[1], item[0]))
    with (args.out_dir / "unknown_spans.tsv").open("w", encoding="utf-8", newline="\n") as file:
        file.write("span\toccurrences\tdocuments\texample\n")
        for span, count, docs in unknown_rows:
            example = unknown_examples.get(span, [""])[0].replace("\t", " ")
            file.write(f"{span}\t{count}\t{docs}\t{example}\n")

    han_total = totals["han_tokens"] or 1
    pair_rows = []
    for candidate, count in pair_occ.items():
        if count < args.min_pair_occ:
            continue
        split = pair_split.get(candidate)
        if split is None:
            continue
        left, right = split
        c_left = han_unigrams.get(left, 0)
        c_right = han_unigrams.get(right, 0)
        if not c_left or not c_right:
            continue
        pmi = math.log2((count * han_total) / (c_left * c_right))
        if pmi < args.min_pmi:
            continue
        pair_rows.append((candidate, count, pair_docs.get(candidate, 0), round(pmi, 3)))
    pair_rows.sort(key=lambda item: (-item[2], -item[1], item[0]))
    with (args.out_dir / "compound_candidates.tsv").open("w", encoding="utf-8", newline="\n") as file:
        file.write("candidate\toccurrences\tdocuments\tpmi\tsplit\texample\n")
        for candidate, count, docs, pmi in pair_rows:
            left, right = pair_split[candidate]
            example = pair_examples.get(candidate, [""])[0].replace("\t", " ")
            file.write(f"{candidate}\t{count}\t{docs}\t{pmi}\t{left}|{right}\t{example}\n")

    reject_rows = [
        (word, reject_reason.get(word, ""), count, reject_docs.get(word, 0), word in base_words)
        for word, count in reject_hits.items()
        if reject_docs.get(word, 0) >= args.min_doc_freq
    ]
    reject_rows.sort(key=lambda item: (-item[3], -item[2], item[0]))
    with (args.out_dir / "rejected_hits.tsv").open("w", encoding="utf-8", newline="\n") as file:
        file.write("word\treason\toccurrences\tdocuments\tin_base_dict\n")
        for word, reason, count, docs, in_base in reject_rows:
            file.write(f"{word}\t{reason}\t{count}\t{docs}\t{int(in_base)}\n")

    with (args.out_dir / "finance_coverage.tsv").open("w", encoding="utf-8", newline="\n") as file:
        file.write("word\toccurrences\tdocuments\n")
        for word in sorted(finance_terms, key=lambda w: (-finance_docs.get(w, 0), w)):
            file.write(f"{word}\t{finance_hits.get(word, 0)}\t{finance_docs.get(word, 0)}\n")

    totals["unknown_token_rate"] = (
        round(totals["unknown_tokens"] / totals["tokens"], 6) if totals["tokens"] else 0.0
    )
    totals["unknown_han_rate"] = (
        round(totals["unknown_han_tokens"] / totals["han_tokens"], 6)
        if totals["han_tokens"]
        else 0.0
    )
    totals["han_single_char_rate"] = (
        round(totals["han_single_char_tokens"] / totals["han_tokens"], 6)
        if totals["han_tokens"]
        else 0.0
    )

    summary = {
        "corpus": [{"path": str(path), "sha256": sha256_file(path)} for path in corpus_paths],
        "finance": {
            "path": str(args.finance),
            "sha256": sha256_file(args.finance),
            "terms": len(finance_terms),
        },
        "config": {
            "mode": "accurate",
            "entity_plugin": bool(args.entity_plugin),
            "sentence_max_chars": MAX_SENTENCE_CHARS,
            "min_doc_freq": args.min_doc_freq,
            "min_pair_occ": args.min_pair_occ,
            "min_pmi": args.min_pmi,
        },
        "totals": dict(sorted(totals.items())),
        "by_source": {
            name: dict(sorted(stats.items()))
            for name, stats in sorted(by_source.items(), key=lambda item: -item[1]["documents"])
        },
        "unknown_candidates": {"distinct": len(unknown_spans), "kept": len(unknown_rows)},
        "compound_candidates": {"distinct": len(pair_occ), "kept": len(pair_rows)},
        "rejects": {
            "total": len(rejects),
            "occurring_in_corpus": len(reject_hits),
            "kept": len(reject_rows),
        },
        "finance_terms": {
            "total": len(finance_terms),
            "occurring_in_corpus": sum(1 for word in finance_terms if finance_docs.get(word, 0) >= 1),
            "unused": sum(1 for word in finance_terms if finance_docs.get(word, 0) == 0),
        },
    }
    (args.out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(f"documents\t{totals['documents']}")
    print(f"sentences\t{totals['sentences']}")
    print(f"tokens\t{totals['tokens']}")
    print(f"unknown_token_rate\t{totals['unknown_token_rate']}")
    print(f"unknown_han_rate\t{totals['unknown_han_rate']}")
    print(f"han_single_char_rate\t{totals['han_single_char_rate']}")
    print(f"unknown_candidates\t{len(unknown_rows)}")
    print(f"compound_candidates\t{len(pair_rows)}")
    print(f"rejected_hits\t{len(reject_rows)}")
    print(f"finance_terms_in_corpus\t{summary['finance_terms']['occurring_in_corpus']}/{len(finance_terms)}")
    print(f"out\t{args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

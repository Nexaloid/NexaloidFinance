from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_THUOCL_ROOT = Path(r"G:\WordHub\THUOCL\data")
DEFAULT_SOGOU_ROOT = Path(r"G:\WordHub\SogouDict\txt")
DEFAULT_OUT = ROOT / "data" / "releases" / "domain_dicts" / "finance.tsv"
DEFAULT_REVIEWED_TERMS = ROOT / "data" / "reviewed" / "finance_news_terms.tsv"
DEFAULT_SCORE_FLOORS = ROOT / "data" / "reviewed" / "finance_score_floors.tsv"
DEFAULT_EXTRA_TERMS = ROOT / "data" / "reviewed" / "finance_extra_terms.tsv"
SOGOU_PSEUDO_FREQUENCY = 1000

SOGOU_SOURCE_TITLES = {
    "资产评估常用词汇",
    "股票金融词汇",
    "社会保险",
    "社会保险国家标准_v0.1",
    "财经金融词汇大全【官方推荐】",
    "保险词汇【官方推荐】",
    "企业会计准则",
    "财务会计",
    "西方经济学常见名词",
    "证券研究",
    "财务会计 财会词汇大全【官方推荐】",
    "期货",
    "经济学",
    "税务用词",
    "企业会计准则-会计科目",
    "基金术语",
    "金融理财词汇大全",
    "会计 审计 经济 出纳 常用词汇",
    "经济学词汇二",
    "私募股权投资基金",
    "经济写作常用术语",
    "审计术语",
    "保险名词",
    "期货交易",
    "经济理论一般名词",
    "金融市场名词",
    "金融机构",
    "银行会计与出纳名词",
    "国际金融名词",
    "国际投资名词",
    "基本建设会计名词",
    "农业经济管理名词",
    "【财产保险】常用词汇",
    "商业经济基础理论与知识",
}

SOGOU_TRUSTED_SOURCE_TITLES = {
    "股票金融词汇",
    "社会保险",
    "社会保险国家标准_v0.1",
    "企业会计准则",
    "财务会计",
    "西方经济学常见名词",
    "证券研究",
    "经济学",
    "税务用词",
    "企业会计准则-会计科目",
    "基金术语",
    "会计 审计 经济 出纳 常用词汇",
    "审计术语",
    "保险名词",
    "期货交易",
    "经济理论一般名词",
    "金融市场名词",
    "金融机构",
    "银行会计与出纳名词",
    "国际金融名词",
    "国际投资名词",
    "商业经济基础理论与知识",
}

FINANCE_ANCHORS = (
    "财经", "金融", "证券", "股票", "股权", "股东", "股份", "股价", "股市", "股息", "股利", "配股",
    "基金", "银行", "保险", "保单", "保费", "保额", "理赔", "投保", "承保", "再保险", "免赔", "赔付",
    "会计", "财务", "审计", "税务", "纳税", "出纳", "记账", "账簿", "帐簿", "科目", "凭证", "核算",
    "摊销", "折旧", "计提", "损益", "借方", "贷方", "报表", "资产", "负债", "利润", "盈利", "营收",
    "债券", "转债", "国债", "期货", "期权", "投资", "融资", "资本", "货币", "外汇", "汇率", "利率",
    "信贷", "贷款", "存款", "信用", "征信", "票据", "结算", "支付", "账户", "帐户", "现金流",
    "收益", "红利", "估值", "评估", "市值", "净值", "市盈率", "市净率", "交易所", "经纪", "券商", "承销", "保荐",
    "质押", "抵押", "担保", "套期", "套利", "对冲", "杠杆", "做多", "做空", "多头", "空头",
    "牛市", "熊市", "涨停", "跌停", "停牌", "复牌", "除权", "除息", "复权", "分红", "增发", "定增",
    "上市", "退市", "蓝筹", "权证", "板块", "大盘", "成交", "换手率", "量比", "委比", "振幅", "K线",
    "仓位", "持仓", "建仓", "平仓", "清仓", "补仓", "头寸", "盘口", "熔断", "交割", "申购", "赎回",
    "配售", "中签", "清算", "贴现", "承兑", "公积金", "保证金", "准备金", "坏账", "呆账", "核销",
    "偿债", "偿付", "风险", "财政", "预算", "经济", "边际", "通胀", "通缩", "通货", "生产总值",
    "机会成本", "沉没成本", "供给", "需求", "价格指数", "购买力", "关税", "贸易", "并购", "收购", "重组",
)

FINANCE_ABBREVIATIONS = {
    "GDP", "GNP", "CPI", "PPI", "ETF", "LOF", "IPO", "ROE", "ROA", "PE", "PB", "LPR",
    "QFII", "QDII", "REIT", "REITs", "M0", "M1", "M2", "A股", "B股", "H股", "T+0", "T+1",
}

ALLOWED_PUNCTUATION = set(".#+-%/&")
ORGANIZATION_SUFFIXES = (
    "有限公司", "保险公司", "投资公司", "证券公司", "资产管理公司", "信托投资公司", "分公司", "株式会社",
)
GENERIC_ORGANIZATION_TERMS = {
    "有限公司", "股份有限公司", "有限责任公司", "保险公司", "投资公司", "证券公司", "资产管理公司", "信托投资公司",
}
NON_TERM_SUFFIXES = ("大学", "学院", "日报", "时报", "网站", "基金会")
META_PHRASES = ("专业术语", "常用词汇", "词汇大全", "名词解释")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_title(path: Path) -> str:
    return re.sub(r"^\d+_", "", path.stem)


def source_title_from_tag(source: str) -> str:
    return re.sub(r"^\d+_", "", source.removeprefix("sogou:"))


def select_sogou_sources(root: Path) -> list[Path]:
    selected = [path for path in root.glob("*.txt") if source_title(path) in SOGOU_SOURCE_TITLES]
    found = {source_title(path) for path in selected}
    missing = sorted(SOGOU_SOURCE_TITLES - found)
    if missing:
        raise FileNotFoundError(f"missing Sogou finance sources: {', '.join(missing)}")
    return sorted(selected)


def normalize_word(raw: str) -> str:
    return unicodedata.normalize("NFKC", raw).strip()


def quality_reason(word: str) -> str | None:
    if len(word) < 2:
        return "too_short"
    if len(word) > 12:
        return "too_long"
    if any(char.isspace() for char in word):
        return "has_space"
    if word.isdigit():
        return "numeric"
    if re.search(r"https?://|www\.", word, re.IGNORECASE):
        return "url"
    if word.endswith(ORGANIZATION_SUFFIXES) and word not in GENERIC_ORGANIZATION_TERMS:
        return "organization_name"
    if word.endswith(NON_TERM_SUFFIXES):
        return "non_term_entity"
    if any(phrase in word for phrase in META_PHRASES):
        return "meta_label"
    if len(word) >= 6 and len(set(word)) <= 2:
        return "repeated_chars"
    for char in word:
        if unicodedata.category(char)[0] in {"L", "N"} or char in ALLOWED_PUNCTUATION:
            continue
        return "invalid_character"
    return None


def confidence_reason(word: str, sources: set[str]) -> str | None:
    if any(source.startswith("news:") or source.startswith("extra:") for source in sources):
        return None
    folded = word.casefold()
    if word not in FINANCE_ABBREVIATIONS and not any(anchor.casefold() in folded for anchor in FINANCE_ANCHORS):
        return "low_domain_confidence"
    if "thuocl:caijing" in sources or len(sources) >= 2:
        return None
    title = source_title_from_tag(next(iter(sources)))
    return None if title in SOGOU_TRUSTED_SOURCE_TITLES else "low_source_confidence"


def weight_for(
    word: str,
    sources: set[str],
    thuocl_df: dict[str, int],
    reviewed_frequency: dict[str, int],
    extra_frequency: dict[str, int],
) -> int:
    sogou_sources = sum(source.startswith("sogou:") for source in sources)
    return (
        thuocl_df.get(word, 0)
        + sogou_sources * SOGOU_PSEUDO_FREQUENCY
        + reviewed_frequency.get(word, 0)
        + extra_frequency.get(word, 0)
    )


def pos_for(word: str) -> str:
    return "nx" if any(char.isascii() and char.isalnum() for char in word) else "n"


def load_reviewed_terms(path: Path) -> dict[str, int]:
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file, delimiter="\t")
        expected = [
            "word", "document_count", "occurrence_count", "window_start_utc", "window_end_utc",
            "corpus_sha256", "corpus_gzip_sha256",
        ]
        if reader.fieldnames != expected:
            raise ValueError(f"invalid reviewed finance terms header: {path}")
        terms: dict[str, int] = {}
        for row in reader:
            word = normalize_word(row["word"])
            documents = int(row["document_count"])
            occurrences = int(row["occurrence_count"])
            if not word or documents <= 0 or occurrences < documents:
                raise ValueError(f"invalid reviewed finance term: {row}")
            if word in terms:
                raise ValueError(f"duplicate reviewed finance term: {word}")
            start = datetime.fromisoformat(row["window_start_utc"].replace("Z", "+00:00"))
            end = datetime.fromisoformat(row["window_end_utc"].replace("Z", "+00:00"))
            if start.tzinfo is None or end.tzinfo is None or end <= start:
                raise ValueError(f"invalid news window for reviewed finance term: {word}")
            if any(len(row[field]) != 64 or not re.fullmatch(r"[0-9a-f]{64}", row[field]) for field in ("corpus_sha256", "corpus_gzip_sha256")):
                raise ValueError(f"invalid corpus hash for reviewed finance term: {word}")
            terms[word] = occurrences
    return terms


def load_score_floors(path: Path) -> dict[str, float]:
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file, delimiter="\t")
        if reader.fieldnames != ["word", "minimum_score"]:
            raise ValueError(f"invalid finance score floor header: {path}")
        floors: dict[str, float] = {}
        for row in reader:
            word = normalize_word(row["word"])
            score = float(row["minimum_score"])
            if not word or not math.isfinite(score) or word in floors:
                raise ValueError(f"invalid finance score floor: {row}")
            floors[word] = score
    return floors


def load_extra_terms(path: Path) -> dict[str, int]:
    """Reviewed corpus-derived additions: word -> news document count."""
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader((line for line in file if not line.startswith("#")), delimiter="\t")
        if reader.fieldnames != ["word", "documents", "category", "note"]:
            raise ValueError(f"invalid extra terms header: {path}")
        terms: dict[str, int] = {}
        for row in reader:
            word = normalize_word(row["word"])
            documents = int(row["documents"])
            if not word or documents <= 0 or word in terms:
                raise ValueError(f"invalid extra term: {row}")
            terms[word] = documents
        return terms


def load_candidates(
    thuocl: Path,
    sogou_sources: list[Path],
    reviewed_terms: Path,
    extra_terms: Path,
) -> tuple[dict[str, set[str]], dict[str, int], dict[str, int], dict[str, int], int]:
    sources: dict[str, set[str]] = defaultdict(set)
    thuocl_df: dict[str, int] = {}
    reviewed_frequency = load_reviewed_terms(reviewed_terms)
    extra_frequency = load_extra_terms(extra_terms)
    raw_lines = 0

    for raw in thuocl.read_text(encoding="utf-8").splitlines():
        parts = raw.split()
        if len(parts) < 2:
            continue
        word = normalize_word(parts[0])
        try:
            frequency = int(parts[1])
        except ValueError:
            continue
        if word and frequency > 0:
            sources[word].add("thuocl:caijing")
            thuocl_df[word] = max(frequency, thuocl_df.get(word, 0))
            raw_lines += 1

    for path in sogou_sources:
        words = {
            normalize_word(raw.split("\t", 1)[0])
            for raw in path.read_text(encoding="utf-8").splitlines()
        }
        tag = f"sogou:{path.stem}"
        for word in words:
            if word:
                sources[word].add(tag)
                raw_lines += 1

    reviewed_tag = f"news:{reviewed_terms.stem}"
    for word in reviewed_frequency:
        sources[word].add(reviewed_tag)
        raw_lines += 1

    extra_tag = f"extra:{extra_terms.stem}"
    for word in extra_frequency:
        sources[word].add(extra_tag)
        raw_lines += 1

    return sources, thuocl_df, reviewed_frequency, extra_frequency, raw_lines


def write_outputs(
    out: Path,
    sources: dict[str, set[str]],
    thuocl_df: dict[str, int],
    reviewed_frequency: dict[str, int],
    extra_frequency: dict[str, int],
    score_floors: dict[str, float],
    source_files: list[Path],
    raw_lines: int,
) -> dict[str, int]:
    kept: dict[str, tuple[float, str]] = {}
    rejected: list[tuple[str, str]] = []
    reasons: Counter[str] = Counter()

    for word, word_sources in sources.items():
        reason = quality_reason(word)
        if reason is None:
            reason = confidence_reason(word, word_sources)
        if reason:
            reasons[reason] += 1
            rejected.append((word, reason))
            continue
        kept[word] = (0.0, pos_for(word))

    weights = {
        word: weight_for(word, sources[word], thuocl_df, reviewed_frequency, extra_frequency)
        for word in kept
    }
    total_weight = sum(weights.values())
    if total_weight <= 0:
        raise AssertionError("finance dictionary has no scoring weight")
    log_total = math.log(total_weight)
    raw_scores = {
        word: (math.log(weights[word]) - log_total, pos)
        for word, (_, pos) in kept.items()
    }
    unknown_floors = score_floors.keys() - raw_scores.keys()
    if unknown_floors:
        raise AssertionError(f"score floors reference missing finance terms: {sorted(unknown_floors)}")
    kept = {
        word: (max(score, score_floors.get(word, -math.inf)), pos)
        for word, (score, pos) in raw_scores.items()
    }
    if any(not math.isfinite(score) for score, _ in kept.values()):
        raise AssertionError("domain scores must be finite")

    required = {
        "金融", "股票", "资产负债表", "市盈率", "期货交易", "社会保险",
        "闪迪", "利弗莫尔", "BOSS直聘", "中概股", "美股", "跌超",
    }
    missing = required - kept.keys()
    if missing:
        raise AssertionError(f"finance probes missing: {sorted(missing)}")
    if any(word.endswith(NON_TERM_SUFFIXES) for word in kept):
        raise AssertionError("non-term entity passed filtering")
    if any(word.endswith(ORGANIZATION_SUFFIXES) and word not in GENERIC_ORGANIZATION_TERMS for word in kept):
        raise AssertionError("organization name passed filtering")
    if len(kept) != len(set(kept)):
        raise AssertionError("duplicate output words")

    out.parent.mkdir(parents=True, exist_ok=True)
    audit = out.with_name(f"{out.stem}.audit.tsv")
    rejects = out.with_name(f"{out.stem}.rejects.tsv")
    manifest = out.with_name(f"{out.stem}.manifest.json")

    with out.open("w", encoding="utf-8", newline="\n") as file:
        file.write("# word\tscore\tpos\n")
        for word in sorted(kept):
            score, pos = kept[word]
            file.write(f"{word}\t{score:.8f}\t{pos}\n")

    with audit.open("w", encoding="utf-8", newline="\n") as file:
        file.write("word\tscore\traw_score\tscore_floor\tpos\tweight\tsource_count\tthuocl_df\tnews_occurrences\textra_documents\tsources\n")
        for word in sorted(kept):
            score, pos = kept[word]
            raw_score = raw_scores[word][0]
            floor_text = f"{score_floors[word]:.8f}" if word in score_floors else ""
            word_sources = sorted(sources[word])
            file.write(
                f"{word}\t{score:.8f}\t{raw_score:.8f}\t"
                f"{floor_text}\t{pos}\t{weights[word]}\t{len(word_sources)}\t"
                f"{thuocl_df.get(word, 0)}\t{reviewed_frequency.get(word, 0)}\t"
                f"{extra_frequency.get(word, 0)}\t"
                f"{','.join(word_sources)}\n"
            )

    with rejects.open("w", encoding="utf-8", newline="\n") as file:
        file.write("word\treason\tsource_count\tsources\n")
        for word, reason in sorted(rejected):
            word_sources = sorted(sources[word])
            file.write(f"{word}\t{reason}\t{len(word_sources)}\t{','.join(word_sources)}\n")

    manifest_data = {
        "version": 1,
        "domain": "finance",
        "distribution": "internal-review",
        "license": {
            "thuocl": "MIT",
            "sogou": "unknown; do not redistribute until source licensing is cleared",
        },
        "inputs": [
            {
                "path": str(path),
                "sha256": sha256(path),
                "license": (
                    "MIT" if path.name == "THUOCL_caijing.txt"
                    else "internal-derived-metadata"
                    if path.name in {DEFAULT_REVIEWED_TERMS.name, DEFAULT_SCORE_FLOORS.name, DEFAULT_EXTRA_TERMS.name}
                    else "unknown"
                ),
            }
            for path in source_files
        ],
        "counts": {
            "source_files": len(source_files),
            "raw_unique_source_rows": raw_lines,
            "unique_candidates": len(sources),
            "kept": len(kept),
            "rejected": len(rejected),
            "rejection_reasons": dict(sorted(reasons.items())),
            "total_scoring_weight": total_weight,
            "score_floors": len(score_floors),
        },
        "selection": {
            "sogou_sources": sorted(SOGOU_SOURCE_TITLES),
            "trusted_single_source_sogou": sorted(SOGOU_TRUSTED_SOURCE_TITLES),
            "max_word_chars": 12,
            "sogou_pseudo_frequency": SOGOU_PSEUDO_FREQUENCY,
            "policy": "finance anchor plus THUOCL, multi-source, or trusted Sogou source",
        },
        "scoring": {
            "raw": "normalized log source weight",
            "floor_margin": 0.5,
            "floor_count": len(score_floors),
        },
        "outputs": {
            "dictionary": {"path": str(out), "sha256": sha256(out)},
            "audit": {"path": str(audit), "sha256": sha256(audit)},
            "rejects": {"path": str(rejects), "sha256": sha256(rejects)},
        },
    }
    manifest.write_text(json.dumps(manifest_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"kept": len(kept), "rejected": len(rejected), "sources": len(source_files)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Build an internal-review finance tokenizer dictionary.")
    parser.add_argument("--thuocl-root", type=Path, default=DEFAULT_THUOCL_ROOT)
    parser.add_argument("--sogou-root", type=Path, default=DEFAULT_SOGOU_ROOT)
    parser.add_argument("--reviewed-terms", type=Path, default=DEFAULT_REVIEWED_TERMS)
    parser.add_argument("--score-floors", type=Path, default=DEFAULT_SCORE_FLOORS)
    parser.add_argument("--extra-terms", type=Path, default=DEFAULT_EXTRA_TERMS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    thuocl = args.thuocl_root / "THUOCL_caijing.txt"
    if not thuocl.is_file():
        raise FileNotFoundError(thuocl)
    if not args.sogou_root.is_dir():
        raise FileNotFoundError(args.sogou_root)
    if not args.reviewed_terms.is_file():
        raise FileNotFoundError(args.reviewed_terms)

    sogou_sources = select_sogou_sources(args.sogou_root)
    sources, thuocl_df, reviewed_frequency, extra_frequency, raw_lines = load_candidates(
        thuocl,
        sogou_sources,
        args.reviewed_terms,
        args.extra_terms,
    )
    score_floors = load_score_floors(args.score_floors)
    source_files = [thuocl, *sogou_sources, args.reviewed_terms]
    if args.extra_terms.is_file():
        source_files.append(args.extra_terms)
    if args.score_floors.is_file():
        source_files.append(args.score_floors)
    counts = write_outputs(
        args.out,
        sources,
        thuocl_df,
        reviewed_frequency,
        extra_frequency,
        score_floors,
        source_files,
        raw_lines,
    )
    print(f"sources\t{counts['sources']}")
    print(f"kept\t{counts['kept']}")
    print(f"rejected\t{counts['rejected']}")
    print(f"out\t{args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

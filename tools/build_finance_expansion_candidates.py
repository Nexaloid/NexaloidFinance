"""Assemble finance dictionary expansion candidates from corpus analysis output.

Reads the derived reports produced by ``analyze_finance_corpus.py`` and merges
three independent evidence pools into one review file:

- ``unknown``   : Han spans the tokenizer could not resolve at all.
- ``compound``  : adjacent-token compounds that behave like terms (PMI signal).
- ``rejected``  : previously rejected finance candidates that occur in news and
                  are absent from the base dictionary.

Output is a review worksheet, not a release input. Nothing is promoted until a
human fills the ``decision`` column and the release gate is rerun.

Counts only: no article text is copied, matching the existing
``data/reviewed/finance_news_terms.tsv`` privacy stance.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ANALYSIS = ROOT / "data" / "derived" / "finance_corpus"
DEFAULT_OUT = ROOT / "data" / "reviewed" / "finance_expansion_round1.tsv"

COLUMNS = [
    "word",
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

# Subset of build_finance_dict.FINANCE_ANCHORS: enough to pre-sort the worksheet.
FINANCE_ANCHORS = (
    "财经", "金融", "证券", "股票", "股权", "股东", "股份", "股价", "股市", "股息", "股利", "配股",
    "基金", "银行", "保险", "保单", "保费", "保额", "理赔", "投保", "承保", "再保险", "免赔", "赔付",
    "会计", "财务", "审计", "税务", "纳税", "出纳", "记账", "账簿", "帐簿", "科目", "凭证", "核算",
    "摊销", "折旧", "计提", "损益", "借方", "贷方", "报表", "资产", "负债", "利润", "盈利", "营收",
    "债券", "转债", "国债", "期货", "期权", "投资", "融资", "资本", "货币", "外汇", "汇率", "利率",
    "信贷", "贷款", "存款", "信用", "征信", "票据", "结算", "支付", "账户", "帐户", "现金流",
    "收益", "红利", "估值", "评估", "市值", "净值", "市盈率", "市净率", "交易所", "经纪", "券商",
    "承销", "保荐", "质押", "抵押", "担保", "套期", "套利", "对冲", "杠杆", "做多", "做空", "多头",
    "空头", "牛市", "熊市", "涨停", "跌停", "停牌", "复牌", "除权", "除息", "复权", "分红", "增发",
    "定增", "上市", "退市", "蓝筹", "权证", "板块", "大盘", "成交", "换手率", "量比", "委比",
    "振幅", "K线", "仓位", "持仓", "建仓", "平仓", "清仓", "补仓", "头寸", "盘口", "熔断", "交割",
    "申购", "赎回", "配售", "中签", "清算", "贴现", "承兑", "公积金", "保证金", "准备金", "坏账",
    "呆账", "核销", "偿债", "偿付", "风险", "财政", "预算", "经济", "边际", "通胀", "通缩", "通货",
    "生产总值", "机会成本", "沉没成本", "供给", "需求", "价格指数", "购买力", "关税", "贸易", "并购",
    "收购", "重组", "研报", "涨幅", "跌幅", "涨超", "涨逾", "收报", "现报", "科创板", "创业板",
    "主板", "北交所", "上交所", "深交所", "港交所", "中证", "沪深", "上证", "深证", "复牌", "解禁",
    "限售", "总股本", "流通股", "募资", "募集资金", "回购", "增持", "减持", "举牌", "财报", "季报",
    "年报", "中报", "预告", "业绩", "净利", "净利润", "营业", "毛利", "现金流", "负债率", "周转率",
)


def load_rows(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Merge corpus evidence into a finance expansion worksheet.")
    parser.add_argument("--analysis-dir", type=Path, default=DEFAULT_ANALYSIS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--min-compound-docs", type=int, default=3)
    parser.add_argument("--min-rejected-docs", type=int, default=3)
    args = parser.parse_args()

    merged: dict[str, dict[str, object]] = {}

    def merge(word: str, pool: str, occurrences: int, documents: int, **extra: object) -> None:
        row = merged.setdefault(
            word,
            {
                "pools": set(),
                "occurrences": 0,
                "documents": 0,
                "pmi": "",
                "split": "",
                "in_base_dict": "",
            },
        )
        row["pools"].add(pool)  # type: ignore[union-attr]
        row["occurrences"] = max(int(row["occurrences"]), occurrences)  # type: ignore[arg-type]
        row["documents"] = max(int(row["documents"]), documents)  # type: ignore[arg-type]
        for key, value in extra.items():
            if value not in (None, ""):
                row[key] = value

    for row in load_rows(args.analysis_dir / "unknown_spans.tsv"):
        merge(row["span"], "unknown", int(row["occurrences"]), int(row["documents"]))

    for row in load_rows(args.analysis_dir / "compound_candidates.tsv"):
        documents = int(row["documents"])
        if documents < args.min_compound_docs:
            continue
        merge(
            row["candidate"],
            "compound",
            int(row["occurrences"]),
            documents,
            pmi=row["pmi"],
            split=row["split"],
        )

    for row in load_rows(args.analysis_dir / "rejected_hits.tsv"):
        documents = int(row["documents"])
        if documents < args.min_rejected_docs:
            continue
        # Base-dictionary words already tokenize as one unit; promoting them adds
        # nothing. Only absent words are genuine coverage gaps.
        if row.get("in_base_dict") == "1":
            continue
        merge(
            row["word"],
            "rejected",
            int(row["occurrences"]),
            documents,
            in_base_dict=row.get("in_base_dict", ""),
        )

    rows = []
    for word, data in merged.items():
        has_anchor = int(any(anchor in word for anchor in FINANCE_ANCHORS))
        docs = int(data["documents"])
        if "unknown" in data["pools"] or docs >= 10:  # type: ignore[operator]
            priority = 1
        elif docs >= 5 and has_anchor:
            priority = 2
        else:
            priority = 3
        rows.append(
            {
                "word": word,
                "pools": "+".join(sorted(data["pools"])),  # type: ignore[arg-type]
                "occurrences": data["occurrences"],
                "documents": data["documents"],
                "pmi": data["pmi"],
                "split": data["split"],
                "in_base_dict": data["in_base_dict"],
                "has_finance_anchor": has_anchor,
                "priority": priority,
                "decision": "",
                "note": "",
            }
        )

    rows.sort(
        key=lambda item: (
            int(item["priority"]),
            -int(item["documents"]),
            -int(item["has_finance_anchor"]),
            str(item["word"]),
        )
    )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="\n") as file:
        writer = csv.DictWriter(file, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    pools = {}
    for row in rows:
        for pool in str(row["pools"]).split("+"):
            pools[pool] = pools.get(pool, 0) + 1
    print(json.dumps({"rows": len(rows), "pools": pools, "out": str(args.out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

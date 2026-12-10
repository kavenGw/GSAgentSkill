"""Look up complete entries in a Markdown glossary, indexing it in memory on each run."""

import argparse
from dataclasses import dataclass, field
from pathlib import Path
import re
import sys

HEADING = re.compile(r"^\*\*[^*]+\*\*(?:、\*\*[^*]+\*\*)*[：:]\s*$")
BOLD = re.compile(r"\*\*([^*]+)\*\*")
PAREN = re.compile(r"^(.*?)\s*[（(]([^（）()]+)[）)]\s*$")
AVOID_PREFIX = "_Avoid_"
DEFAULT_FULL_THRESHOLD = 1500
DEFAULT_MAX_ENTRIES = 12

TERM_EXACT, TERM_PARTIAL, BODY, AVOID = range(4)
REASON_LABEL = {
    TERM_EXACT: "规范词",
    TERM_PARTIAL: "规范词（部分）",
    BODY: "正文",
    AVOID: "_Avoid_（易混或禁用词，非同义）",
}


@dataclass
class Entry:
    start: int
    section: str
    terms: list
    aliases: list
    lines: list = field(default_factory=list)

    @property
    def end(self):
        return self.start + len(self.lines) - 1


class GlossaryError(Exception):
    pass


def read_source(path):
    try:
        raw = Path(path).read_bytes()
    except OSError as error:
        raise GlossaryError(f"无法读取术语源 {path}: {error.strerror or error}")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise GlossaryError(f"术语源不是 UTF-8: {path}（字节 {error.start}）")


def aliases_of(term):
    names = [term]
    match = PAREN.match(term)
    if match:
        names += [part.strip() for part in match.groups() if part.strip()]
    return names


def parse(text):
    lines = text.splitlines()
    entries, warnings = [], []
    section, current = "", None
    for number, line in enumerate(lines, 1):
        if line.startswith("#"):
            current = None
            section = line.lstrip("#").strip()
            continue
        if HEADING.match(line):
            terms = BOLD.findall(line)
            current = Entry(number, section, terms, [a.casefold() for t in terms for a in aliases_of(t)], [line])
            entries.append(current)
            continue
        if line.startswith("**") and line.rstrip().endswith(("：", ":")):
            warnings.append(f"L{number} 疑似术语标题但格式无法识别: {line}")
        if current is not None:
            current.lines.append(line)
        elif line.startswith(AVOID_PREFIX):
            warnings.append(f"L{number} _Avoid_ 行不属于任何条目")
    for entry in entries:
        while len(entry.lines) > 1 and not entry.lines[-1].strip():
            entry.lines.pop()
    seen = {}
    for entry in entries:
        for term in entry.terms:
            key = term.casefold()
            if key in seen:
                warnings.append(f"术语「{term}」重复定义: L{seen[key]} 与 L{entry.start}")
            seen.setdefault(key, entry.start)
    if not entries:
        raise GlossaryError("未识别到任何术语条目；条目标题应为独占一行的 **术语**： 或 **甲**、**乙**：")
    return lines, entries, warnings


def match_entry(entry, keyword):
    key = keyword.casefold()
    hits = []
    if key in entry.aliases:
        hits.append((TERM_EXACT, entry.start))
    elif any(key in alias for alias in entry.aliases):
        hits.append((TERM_PARTIAL, entry.start))
    for offset, line in enumerate(entry.lines[1:], 1):
        if key in line.casefold():
            kind = AVOID if line.startswith(AVOID_PREFIX) else BODY
            hits.append((kind, entry.start + offset))
    return hits


def search(entries, keywords):
    results, missing = {}, []
    for keyword in keywords:
        found = False
        for entry in entries:
            for kind, line in match_entry(entry, keyword):
                found = True
                results.setdefault(entry.start, (entry, []))[1].append((kind, line, keyword))
        if not found:
            missing.append(keyword)
    ranked = sorted(results.values(), key=lambda item: (min(h[0] for h in item[1]), item[0].start))
    return ranked, missing


def split_mentions(ranked):
    defined = {keyword for _, hits in ranked for kind, _, keyword in hits if kind in (TERM_EXACT, TERM_PARTIAL)}
    expanded, mentions = [], []
    for item in ranked:
        only_mentions = all(kind == BODY and keyword in defined for kind, _, keyword in item[1])
        (mentions if only_mentions else expanded).append(item)
    return expanded, mentions


def describe(hits):
    grouped = {}
    for kind, line, keyword in hits:
        grouped.setdefault((keyword, kind), []).append(line)
    parts = []
    for (keyword, kind), numbers in grouped.items():
        where = "" if kind in (TERM_EXACT, TERM_PARTIAL) else " " + ",".join(f"L{n}" for n in numbers)
        parts.append(f"「{keyword}」{REASON_LABEL[kind]}{where}")
    return "；".join(parts)


def render_search(path, entries, ranked, missing, max_entries, expand_mentions, out):
    out.append(f"源: {path}（{len(entries)} 条，检索模式）")
    ranked, mentions = (ranked, []) if expand_mentions else split_mentions(ranked)
    shown = ranked[:max_entries]
    for entry, hits in shown:
        location = f"L{entry.start}-{entry.end}" if entry.end > entry.start else f"L{entry.start}"
        section = f" · {entry.section}" if entry.section else ""
        out.append("")
        out.append(f"### {'、'.join(entry.terms)}  {location}{section}")
        out.append(f"命中: {describe(hits)}")
        out.extend(entry.lines)
    if len(ranked) > max_entries:
        omitted = ranked[max_entries:]
        out.append("")
        out.append(f"结果过多: 共命中 {len(ranked)} 条，只返回前 {max_entries} 条完整原文，以下 {len(omitted)} 条未返回，"
                   "请收窄关键词、改查规范词或调高 --max-entries:")
        out.append("；".join(f"{'、'.join(e.terms)} L{e.start}" for e, _ in omitted))
    if mentions:
        out.append("")
        out.append(f"仅正文提及、未展开的 {len(mentions)} 条（关键词已有规范词条目；需要时按条目名补查或加 --mentions full）:")
        out.append("；".join(f"{'、'.join(e.terms)} L{e.start}（{'、'.join(dict.fromkeys(k for _, _, k in hits))}）"
                             for e, hits in mentions))
    if missing:
        out.append("")
        out.append(f"未命中: {'、'.join(missing)}（仅说明本术语表无该字面匹配，不代表概念不存在）")


def main():
    parser = argparse.ArgumentParser(description="Look up complete glossary entries.")
    parser.add_argument("--source", required=True, help="Markdown glossary path")
    parser.add_argument("--mode", choices=("auto", "full", "search"), default="auto")
    parser.add_argument("--full-threshold", type=int, default=DEFAULT_FULL_THRESHOLD,
                        help="auto mode prints the whole file when it has at most this many characters")
    parser.add_argument("--max-entries", type=int, default=DEFAULT_MAX_ENTRIES)
    parser.add_argument("--mentions", choices=("list", "full"), default="list",
                        help="entries that only mention an already defined keyword: list names or print in full")
    parser.add_argument("keywords", nargs="*")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    try:
        text = read_source(args.source)
        lines, entries, warnings = parse(text)
    except GlossaryError as error:
        print(f"错误: {error}", file=sys.stderr)
        return 2

    keywords = list(dict.fromkeys(k.strip() for k in args.keywords if k.strip()))
    mode = args.mode
    if mode == "auto":
        mode = "full" if len(text) <= args.full_threshold or not keywords else "search"
    if mode == "search" and not keywords:
        print("错误: 检索模式需要至少一个关键词", file=sys.stderr)
        return 2
    if args.max_entries < 1:
        print("错误: --max-entries 必须为正数", file=sys.stderr)
        return 2

    out = []
    if mode == "full":
        out.append(f"源: {args.source}（{len(entries)} 条，{len(lines)} 行，全文模式；关键词不做筛选）")
        out.append("")
        out.extend(lines)
    else:
        ranked, missing = search(entries, keywords)
        render_search(args.source, entries, ranked, missing, args.max_entries, args.mentions == "full", out)
    for warning in warnings:
        out.append(f"格式警告: {warning}")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())

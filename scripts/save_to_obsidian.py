#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
save_to_obsidian.py — 把讲书逐字稿 + 思维导图存档到 Obsidian vault。

功能：
    - 在 vault 下建「讲书稿/」「思维导图/」分类目录
    - 给两篇笔记前置 YAML frontmatter（书名/作者/类型/tags/日期/字数/时长/双链）
    - 幂等维护 MOC 总索引页 00_读书索引.md（按类型 + 按主题，重复运行不重复追加）

用法示例：
    python save_to_obsidian.py \
        --lecture "原子习惯_讲书逐字稿.md" \
        --mindmap "原子习惯_思维导图大纲.md" \
        --title "原子习惯" \
        --author "詹姆斯·克利尔" \
        --tags "自我提升,习惯" \
            [--date "2026-09-09"] \
            [--vault "path/to/vault"]

说明：
    - 纯 Python 标准库实现，无第三方依赖。
    - Obsidian vault 本质是普通文件夹，直接写入 .md 即可被 Obsidian 识别。
    - 字数与时长未显式指定时，脚本自动统计讲书稿中文字数（剔除 Markdown），按 250 字/分钟折算。
    - 书名截断只作用于**文件名与双链**：长书名按 10 字规则生成文件名，
      frontmatter 的 `书名` 字段始终保留传入的完整书名。
    - frontmatter 合并：若输入文件自身以 YAML frontmatter 开头（思维导图模板即如此），
      脚本会先剥离它，再写入标准 frontmatter，避免存档后出现两份 frontmatter：
        · 书名用完整书名（不截断），作者 / 类型 / 日期 / 关联* 以命令行参数为准；
        · tags 取「标准标签 ∪ 源文件 tags」的并集；
        · 源文件独有的字段（如「状态」）原样保留。
      输入文件不含 frontmatter 且书名 ≤10 字时，输出与旧版**字节级等价**。
"""

import argparse
import os
import re
from datetime import date
from pathlib import Path

# Obsidian vault 默认路径：优先读环境变量 OBSIDIAN_VAULT，否则回退到 ~/Documents/Knowledge
DEFAULT_VAULT = os.environ.get("OBSIDIAN_VAULT") or str(Path.home() / "Documents" / "Knowledge")
INDEX_NAME = "00_读书索引.md"
LECTURE_DIR = "讲书稿"
MINDMAP_DIR = "思维导图"
LECTURE_TYPE = "讲书逐字稿"
MINDMAP_TYPE = "思维导图"

_CJK_RE = re.compile(r'[\u4e00-\u9fff\u3400-\u4dbf]')

# 文件开头的 YAML frontmatter：--- ... ---
_FM_RE = re.compile(r'\A\s*---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)', re.DOTALL)
# 合法的 frontmatter 首行形如「键: 值」；用于排除以 --- 分隔线开头的普通 Markdown
_KEY_LINE_RE = re.compile(
    r'^(?:[A-Za-z_][A-Za-z0-9_\-]*|[\u4e00-\u9fff][\u4e00-\u9fffA-Za-z0-9_\-]*)\s*:')
# 这些键由本脚本生成，源文件里的同名键不再重复保留
RESERVED_KEYS = {"书名", "作者", "类型", "tags", "日期", "字数", "时长", "关联导图", "关联讲稿"}


def split_frontmatter(text):
    """若文本以 YAML frontmatter 开头，返回 (字段字典, 正文)；否则返回 ({}, 原文)。

    只解析扁平的「键: 值」行——足够覆盖本 skill 的模板，且无需第三方依赖。
    """
    m = _FM_RE.match(text)
    if not m:
        return {}, text
    raw = m.group(1)
    first = next((ln.strip() for ln in raw.split("\n") if ln.strip()), "")
    if not _KEY_LINE_RE.match(first):
        return {}, text  # 形如以 --- 分隔线开头，不当作 frontmatter
    data = {}
    for ln in raw.split("\n"):
        s = ln.strip()
        if not s or s.startswith("#") or s.startswith("-"):
            continue
        if ":" not in s:
            continue
        k, v = s.split(":", 1)
        k, v = k.strip(), v.strip()
        if k:
            data[k] = v
    return data, text[m.end():]


def parse_inline_tags(value):
    """解析 `[a, b, c]` 或 `a, b` 形式的 tags 值，返回去重列表。"""
    if not value:
        return []
    v = value.strip()
    if v.startswith("[") and v.endswith("]"):
        v = v[1:-1]
    out = []
    for part in v.split(","):
        t = part.strip().strip('"').strip("'").strip()
        if t and t not in out:
            out.append(t)
    return out


def sanitize_title(title, max_len=10):
    """清洗书名：去 Windows 非法字符、去书名号、过长截取。"""
    for ch in '\\/:*?"<>|':
        title = title.replace(ch, '')
    title = title.strip().strip('《》').strip()
    if len(title) > max_len:
        title = title[:max_len]
    return title or "未命名"


def display_title(title):
    """清洗书名用于元数据展示：去 Windows 非法字符、去书名号，**不截断**。

    文件名与双链仍使用 sanitize_title() 的 10 字截断结果，两者互不影响。
    """
    for ch in '\\/:*?"<>|':
        title = title.replace(ch, '')
    return title.strip().strip('《》').strip() or "未命名"


def lecture_name(title):
    return f"《{title}》讲书逐字稿"


def mindmap_name(title):
    return f"《{title}》思维导图"


def strip_markdown(text):
    """剔除 Markdown 语法，返回纯文本（与 word_count_check.py 口径一致）。"""
    text = re.sub(r'```.*?```', ' ', text, flags=re.DOTALL)
    text = re.sub(r'~~~.*?~~~', ' ', text, flags=re.DOTALL)
    text = re.sub(r'`[^`]*`', ' ', text)
    text = re.sub(r'!\[[^\]]*\]\([^)]*\)', ' ', text)
    text = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', text)
    text = re.sub(r'^\s{0,3}#{1,6}\s*', '', text, flags=re.MULTILINE)
    text = re.sub(r'\*\*([^*]+)\*\*', r'\1', text)
    text = re.sub(r'\*([^*]+)\*', r'\1', text)
    text = re.sub(r'__([^_]+)__', r'\1', text)
    text = re.sub(r'_([^_]+)_', r'\1', text)
    text = re.sub(r'~~([^~]+)~~', r'\1', text)
    text = re.sub(r'^\s{0,3}>\s?', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s{0,3}[-*+]\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s{0,3}\d+[.)]\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*\|?[\s:|-]+\|?[\s:|-]*$', '', text, flags=re.MULTILINE)
    text = re.sub(r'\|', ' ', text)
    text = re.sub(r'^\s{0,3}([-*_]\s*){3,}$', '', text, flags=re.MULTILINE)
    text = re.sub(r'<[^>]+>', ' ', text)
    return text


def count_cjk(text):
    return len(_CJK_RE.findall(text))


def build_frontmatter(title, author, note_type, topic_tags, date_str,
                      chars=None, minutes=None, source_fm=None, full_title=None):
    """构造 YAML frontmatter。

    source_fm：源文件自带的 frontmatter 字段。其中非 RESERVED_KEYS 的字段（如「状态」）
    原样保留，tags 取并集。
    full_title：完整书名（不截断），只用于 frontmatter 的「书名」；双链仍用 title 短名。
    """
    source_fm = source_fm or {}
    book = f"《{full_title or title}》"
    tags = ["读书", "讲书" if note_type == LECTURE_TYPE else "思维导图"] + topic_tags
    for t in parse_inline_tags(source_fm.get("tags", "")):
        if t not in tags:
            tags.append(t)
    tags_yaml = "[" + ", ".join(f'"{t}"' for t in tags) + "]"

    lines = [
        "---",
        f"书名: {book}",
        f"作者: {author or '未知'}",
        f"类型: {note_type}",
        f"tags: {tags_yaml}",
        f"日期: {date_str}",
    ]
    if note_type == LECTURE_TYPE:
        if chars is not None:
            lines.append(f"字数: {chars}")
        if minutes is not None:
            lines.append(f"时长: {minutes}")
        lines.append(f'关联导图: "[[{mindmap_name(title)}]]"')
    else:
        lines.append(f'关联讲稿: "[[{lecture_name(title)}]]"')
    # 源文件独有的字段（如「状态」）原样保留，避免模板里的元数据被丢弃
    for k, v in source_fm.items():
        if k not in RESERVED_KEYS and v:
            lines.append(f"{k}: {v}")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def default_index():
    return (
        "# 读书索引\n\n"
        "> 本页由 save_to_obsidian.py 自动维护，请勿手工编辑以下三个区块。\n\n"
        "## 讲书逐字稿\n\n"
        "## 思维导图\n\n"
        "## 按主题\n\n"
    )


def upsert_in_section(content, header, key, new_line):
    """在 header（## 区块）中，若存在含 key 的行则替换，否则追加。幂等。"""
    lines = content.split("\n")
    hi = None
    for i, ln in enumerate(lines):
        if ln.strip() == header:
            hi = i
            break
    if hi is None:
        return content.rstrip("\n") + f"\n{header}\n\n{new_line}\n"

    end = len(lines)
    for j in range(hi + 1, len(lines)):
        if lines[j].startswith("#"):
            end = j
            break

    section = lines[hi + 1:end]
    # 去首尾空行，只保留条目
    while section and not section[0].strip():
        section.pop(0)
    while section and not section[-1].strip():
        section.pop()

    new_section = [""]  # header 后空一行
    replaced = False
    for ln in section:
        if key in ln:
            if not replaced:
                new_section.append(new_line)
                replaced = True
        else:
            new_section.append(ln)
    if not replaced:
        new_section.append(new_line)
    new_section.append("")

    return "\n".join(lines[:hi + 1] + new_section + lines[end:])


def rebuild_topics(content, topic_tags, title):
    """重建「按主题」区块：解析现有主题→链接映射，更新后重写。幂等。"""
    lecture_link = f"[[{lecture_name(title)}]]"
    mindmap_link = f"[[{mindmap_name(title)}]]"

    if "## 按主题" not in content:
        content = content.rstrip("\n") + "\n\n## 按主题\n"

    head, tail = content.split("## 按主题", 1)

    topics = {}
    current = None
    for ln in tail.split("\n"):
        stripped = ln.strip()
        if stripped.startswith("### "):
            current = stripped[4:].strip()
            topics.setdefault(current, [])
        elif stripped.startswith("- [[") and current:
            link = stripped[2:].strip()
            if link not in topics[current]:
                topics[current].append(link)

    for tag in topic_tags:
        topics.setdefault(tag, [])
        if lecture_link not in topics[tag]:
            topics[tag].append(lecture_link)
        if mindmap_link not in topics[tag]:
            topics[tag].append(mindmap_link)

    lines = ["## 按主题"]
    for tag in topics:
        lines.append("")
        lines.append(f"### {tag}")
        for link in topics[tag]:
            lines.append(f"- {link}")

    return head + "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="存档讲书稿与思维导图到 Obsidian vault")
    ap.add_argument("--lecture", required=True, help="讲书逐字稿 Markdown 文件路径")
    ap.add_argument("--mindmap", required=True, help="思维导图大纲 Markdown 文件路径")
    ap.add_argument("--title", required=True,
                    help="书名（不含书名号）；长书名只截断文件名，元数据保留全名")
    ap.add_argument("--author", default="未知", help="作者")
    ap.add_argument("--tags", default="", help="主题标签，逗号分隔，如 自我提升,习惯")
    ap.add_argument("--date", default=None, help="日期 YYYY-MM-DD，默认今天")
    ap.add_argument("--chars", type=int, default=None, help="逐字稿字数（不填则自动统计）")
    ap.add_argument("--minutes", type=int, default=None, help="讲书时长分钟（不填则按 250 字/分钟折算）")
    ap.add_argument("--vault", default=DEFAULT_VAULT, help="vault 目录")
    args = ap.parse_args()

    title = sanitize_title(args.title)          # 文件名 / 双链：10 字短名
    full_title = display_title(args.title)      # frontmatter 书名：完整不截断
    date_str = args.date or date.today().isoformat()
    topic_tags = [t.strip() for t in args.tags.split(",") if t.strip()]

    try:
        lecture_raw = Path(args.lecture).read_text(encoding="utf-8")
        mindmap_raw = Path(args.mindmap).read_text(encoding="utf-8")
    except OSError as e:
        print(f"❌ 读取输入文件失败：{e}")
        raise SystemExit(1)

    # 剥离源文件自带的 frontmatter（若有），避免存档后出现两份
    lecture_fm_src, lecture_content = split_frontmatter(lecture_raw)
    mindmap_fm_src, mindmap_content = split_frontmatter(mindmap_raw)

    # 字数与时长：未显式指定时自动统计
    chars = args.chars
    minutes = args.minutes
    if chars is None:
        chars = count_cjk(strip_markdown(lecture_content))
    if minutes is None:
        minutes = round(chars / 250, 1)

    vault = Path(args.vault)
    lecture_dir = vault / LECTURE_DIR
    mindmap_dir = vault / MINDMAP_DIR
    lecture_dir.mkdir(parents=True, exist_ok=True)
    mindmap_dir.mkdir(parents=True, exist_ok=True)

    lecture_fm = build_frontmatter(title, args.author, LECTURE_TYPE, topic_tags, date_str,
                                   chars, minutes, source_fm=lecture_fm_src,
                                   full_title=full_title)
    mindmap_fm = build_frontmatter(title, args.author, MINDMAP_TYPE, topic_tags, date_str,
                                   source_fm=mindmap_fm_src, full_title=full_title)

    lecture_path = lecture_dir / f"{lecture_name(title)}.md"
    mindmap_path = mindmap_dir / f"{mindmap_name(title)}.md"
    lecture_path.write_text(lecture_fm + lecture_content, encoding="utf-8")
    mindmap_path.write_text(mindmap_fm + mindmap_content, encoding="utf-8")

    # 更新 MOC 索引
    index_path = vault / INDEX_NAME
    content = index_path.read_text(encoding="utf-8") if index_path.exists() else default_index()

    topic_display = "/".join(topic_tags) if topic_tags else "未分类"
    lecture_line = f"- [[{lecture_name(title)}]] — {args.author} · {date_str} · {topic_display}"
    mindmap_line = f"- [[{mindmap_name(title)}]] — {args.author} · {date_str} · {topic_display}"

    content = upsert_in_section(content, "## 讲书逐字稿", f"[[{lecture_name(title)}]]", lecture_line)
    content = upsert_in_section(content, "## 思维导图", f"[[{mindmap_name(title)}]]", mindmap_line)
    content = rebuild_topics(content, topic_tags, title)

    index_path.write_text(content, encoding="utf-8")

    print("✅ 已存档到 Obsidian vault")
    merged = [n for n, fm in (("讲书稿", lecture_fm_src), ("思维导图", mindmap_fm_src)) if fm]
    if merged:
        print(f"   已合并源 frontmatter：{'、'.join(merged)}（成品中仅保留一份 ---）")
    print(f"   vault：{vault}")
    print(f"   书名（元数据）：《{full_title}》  |  文件名短名：《{title}》")
    print(f"   讲书稿：{lecture_path}")
    print(f"   思维导图：{mindmap_path}")
    print(f"   索引：{index_path}")
    print(f"   字数：{chars}，时长：约 {minutes} 分钟")


if __name__ == "__main__":
    main()

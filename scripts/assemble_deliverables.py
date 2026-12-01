#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
assemble_deliverables.py — 内容包批量落盘 + 图谱骨架生成 + 一次性质检

目的：把「一次工具调用写一段」改成「一次工具调用写一批」，把 60+ 次 Edit
压缩到 3-6 次，减少上下文反复重发。规范见 references/performance-budget.md。
只用 Python 标准库。stdout 极简：每个文件一行 + 汇总一行，绝不回显正文。

子命令
  init-graph      生成知识图谱 HTML 骨架；CSS / JS 由脚本注入，模型不读 3.5 万字符样式
  fill            解析内容包，一次写入讲稿 / 导图 / 图谱；--final 时顺带跑完整质检
  check           独立质检：字数 / 占位符 / 模块顺序 / 内链 / 零外链 / 标签配对 / 金句重复
  fix-vault-meta  修正历史存档里被截断的 frontmatter 书名（新存档已写全名）

内容包格式（纯文本，不用 JSON，避免长文转义出错）
  @@@ lecture | 第一段 一条河改道之后
  正文……
  @@@ mindmap | 〇、一页纸总览
  正文……
  @@@ graph | top
  <section id="top">……</section>
  @@@ END

示例
  python assemble_deliverables.py init-graph \
      --graph "书名_知识图谱.html" --title "书名" --preset essence

  python assemble_deliverables.py fill \
      --pack "书名_pack_1.txt" --lecture "书名_讲书逐字稿.md" \
      --mindmap "书名_思维导图大纲.md" --graph "书名_知识图谱.html" \
      --title "完整书名" --author "作者" --tags "沟通,冲突化解"

  python assemble_deliverables.py fill --pack "书名_pack_2.txt" \
      --lecture "书名_讲书逐字稿.md" --mode append --final
"""

import argparse
import json
import os
import re
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
SAMPLE_DIR = os.path.join(SKILL_DIR, "assets", "sample")
DEFAULT_CSS = os.path.join(SAMPLE_DIR, "知识图谱骨架.css")
DEFAULT_JS = os.path.join(SAMPLE_DIR, "知识图谱交互.js")

CN_RE = re.compile(r"[\u4e00-\u9fa5]")
TARGETS = ("lecture", "mindmap", "graph")
MODULES = ["〇", "一", "二", "三", "四", "五", "六", "七", "八"]

# v3 速读版预设区块（与 references/knowledge-graph.md 第三节一致）
PRESETS = {
    "essence": [
        ("top", "一句话命题"),
        ("core", "这本书在反对什么"),
        ("think1", "核心主张一"),
        ("think2", "核心主张二"),
        ("think3", "核心主张三"),
        ("models", "核心方法论"),
        ("limits", "边界与坑"),
        ("close", "收束"),
        ("acts", "今晚就能做"),
        ("index", "回来查"),
        ("foot", "页脚"),
    ],
}


def rd(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def wr(path, text):
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def cn(text):
    return len(CN_RE.findall(text))


def html_cn(html):
    t = re.sub(r"<script[\s\S]*?</script>", " ", html)
    t = re.sub(r"<style[\s\S]*?</style>", " ", t)
    t = re.sub(r"<[^>]+>", " ", t)
    return cn(t)


def html_text(html):
    """HTML → 可读纯文本（去 script/style/svg/标签），用于搬运检测。"""
    t = re.sub(r"<script[\s\S]*?</script>", " ", html)
    t = re.sub(r"<style[\s\S]*?</style>", " ", t)
    t = re.sub(r"<svg[\s\S]*?</svg>", " ", t)
    t = re.sub(r"<[^>]+>", "\n", t)
    t = re.sub(r"&[a-z]+;", " ", t)
    return re.sub(r"[ \t]+", " ", t)


def split_sents(text, min_len=20):
    """按句号/问叹号/换行切句，只保留中文字数 ≥ min_len 的句子（已去空白）。"""
    out = []
    for s in re.split(r"[。！？!?\n]+", text):
        s = re.sub(r"\s+", "", s)
        if cn(s) >= min_len:
            out.append(s)
    return out


def kb(path):
    return os.path.getsize(path) // 1024


# ---------------------------------------------------------------- init-graph

def parse_blocks(spec):
    out = []
    for item in spec.split("|"):
        item = item.strip()
        if not item:
            continue
        if ":" in item:
            bid, name = item.split(":", 1)
        else:
            bid, name = item, item
        bid, name = bid.strip(), name.strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]+", bid):
            raise ValueError("区块 id 只能是字母/数字/下划线/连字符：%r" % bid)
        out.append((bid, name))
    if not out:
        raise ValueError("--blocks 为空")
    if len({b for b, _ in out}) != len(out):
        raise ValueError("--blocks 存在重复 id")
    return out


def cmd_init_graph(a):
    for p, flag in ((a.css, "--css"), (a.js, "--js")):
        if not os.path.exists(p):
            print("FAIL %s 不存在：%s" % (flag, p))
            return 2
    css, js = rd(a.css).rstrip(), rd(a.js).rstrip()
    if getattr(a, "preset", None):
        blocks = list(PRESETS[a.preset])
    elif a.blocks:
        blocks = parse_blocks(a.blocks)
    else:
        print("FAIL 需要提供 --blocks 或 --preset（如 --preset essence）")
        return 2
    nav = "\n".join(
        '  <a href="#%s"><b>%02d</b><i>%s</i></a>' % (bid, i, name)
        for i, (bid, name) in enumerate(blocks)
    )
    slots = "\n".join("<!--B:%s-->" % bid for bid, _ in blocks)
    html = (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        '<meta name="color-scheme" content="light">\n'
        "<title>%s · 全书知识图谱</title>\n"
        "<style>\n%s\n</style>\n"
        "</head>\n<body>\n"
        '<div class="progress"><div class="progress__bar" id="pbar"></div></div>\n'
        '<nav class="rail" id="rail">\n%s\n</nav>\n'
        "%s\n"
        "<script>\n%s\n</script>\n"
        "</body>\n</html>\n"
    ) % (a.title, css, nav, slots, js)
    wr(a.graph, html)
    print("OK init-graph %s  %d 区块 / %dKB  CSS %d字符 JS %d字符 已注入（无需读取）"
          % (os.path.basename(a.graph), len(blocks), kb(a.graph), len(css), len(js)))
    return 0


# ---------------------------------------------------------------- fill

def parse_pack(text):
    blocks = {t: [] for t in TARGETS}
    cur, buf = None, []
    for ln in text.splitlines():
        if ln.startswith("@@@"):
            if cur:
                blocks[cur[0]].append((cur[1], "\n".join(buf).strip("\n")))
                buf = []
            payload = ln[3:].strip()
            if payload.upper() == "END":
                cur = None
                break
            if "|" not in payload:
                raise ValueError("内容包行缺少 '|'：%s" % ln[:80])
            target, label = [x.strip() for x in payload.split("|", 1)]
            if target not in TARGETS:
                raise ValueError("未知 target %r（只能是 %s）" % (target, "/".join(TARGETS)))
            cur = (target, label)
        elif cur:
            buf.append(ln)
    if cur:
        blocks[cur[0]].append((cur[1], "\n".join(buf).strip("\n")))
    if not any(blocks.values()):
        raise ValueError("内容包里没有任何内容块")
    return blocks


def render_md(label, body):
    head = label if label.lstrip().startswith("#") else "## " + label
    return head + "\n\n" + body.strip() + "\n"


def frontmatter(title, author, tags, note_type):
    tag_list = ["读书", "讲书" if note_type == "讲书逐字稿" else "思维导图"]
    for t in (tags or "").split(","):
        t = t.strip()
        if t and t not in tag_list:
            tag_list.append(t)
    lines = [
        "---",
        "书名: 《%s》" % title,
        "作者: %s" % (author or "未知"),
        "类型: %s" % note_type,
        "tags: [%s]" % ", ".join('"%s"' % t for t in tag_list),
        "日期: %s" % date.today().isoformat(),
        "状态: 已完成",
        "---",
    ]
    return "\n".join(lines) + "\n\n"


def cmd_fill(a):
    if not os.path.exists(a.pack):
        print("FAIL 内容包不存在：%s" % a.pack)
        return 2
    blocks = parse_pack(rd(a.pack))
    report = {"pack": a.pack, "mode": a.mode, "files": {}}

    for target, path, note_type in (
        ("lecture", a.lecture, "讲书逐字稿"),
        ("mindmap", a.mindmap, "思维导图"),
    ):
        if not blocks[target]:
            continue
        if not path:
            print("FAIL 内容包含 %s 块，但未指定 --%s" % (target, target))
            return 2
        body = "\n".join(render_md(l, b) for l, b in blocks[target]).rstrip() + "\n"
        if a.mode == "append" and os.path.exists(path):
            wr(path, rd(path).rstrip() + "\n\n" + body)
        else:
            head = frontmatter(a.title, a.author, a.tags, note_type) if a.title else ""
            wr(path, head + body)
        report["files"][target] = {
            "path": path, "blocks": len(blocks[target]),
            "cn": cn(body), "bytes": os.path.getsize(path),
        }
        print("OK %-8s %s  +%d块 / %d字 / %dKB"
              % (target, os.path.basename(path), len(blocks[target]), cn(body), kb(path)))

    if blocks["graph"]:
        if not a.graph:
            print("FAIL 内容包含 graph 块，但未指定 --graph")
            return 2
        if not os.path.exists(a.graph):
            print("FAIL 图谱骨架不存在，请先跑 init-graph：%s" % a.graph)
            return 2
        html = rd(a.graph)
        missing = []
        for label, body in blocks["graph"]:
            slot = "<!--B:%s-->" % label
            if slot not in html:
                missing.append(label)
                continue
            html = html.replace(slot, body.strip(), 1)
        if missing:
            print("FAIL 骨架里找不到占位符：%s" % ", ".join(missing))
            return 2
        wr(a.graph, html)
        report["files"]["graph"] = {
            "path": a.graph, "blocks": len(blocks["graph"]),
            "cn": html_cn(html), "bytes": os.path.getsize(a.graph),
        }
        print("OK graph   %s  填充%d块 / 中文字%d / %dKB / 剩余占位%d"
              % (os.path.basename(a.graph), len(blocks["graph"]), html_cn(html),
                 kb(a.graph), len(re.findall(r"<!--B:[A-Za-z0-9_-]+-->", html))))

    if a.report:
        wr(a.report, json.dumps(report, ensure_ascii=False, indent=1) + "\n")

    if a.final:
        # 最后一批可能只填了讲稿；按内容包名推断其余交付物，只校验实际已落盘的文件，
        # 保证 --final 一次覆盖三份，而不是漏检导图和图谱。
        stem = re.sub(r"_pack.*$", "", os.path.splitext(os.path.basename(a.pack))[0])
        base = os.path.dirname(os.path.abspath(a.pack))
        guess = {
            "lecture": os.path.join(base, stem + "_讲书逐字稿.md"),
            "mindmap": os.path.join(base, stem + "_思维导图大纲.md"),
            "graph": os.path.join(base, stem + "_知识图谱.html"),
        }
        def existing(p):
            return p if p and os.path.exists(p) else None
        return cmd_check(argparse.Namespace(
            lecture=existing(a.lecture or guess["lecture"]),
            mindmap=existing(a.mindmap or guess["mindmap"]),
            graph=existing(a.graph or guess["graph"]),
            min_lecture=a.min_lecture, min_graph=a.min_graph, report=None))
    return 0


# ---------------------------------------------------------------- check

def cmd_check(a):
    fails, warns, stats = [], [], {}

    if a.lecture and os.path.exists(a.lecture):
        n = cn(rd(a.lecture))
        stats["lecture_cn"] = n
        if n < a.min_lecture:
            fails.append("讲稿 %d字 < %d字下限" % (n, a.min_lecture))
    elif a.lecture:
        fails.append("讲稿不存在：%s" % a.lecture)

    if a.mindmap and os.path.exists(a.mindmap):
        s = rd(a.mindmap)
        mods = re.findall(r"^## ([〇一二三四五六七八])、", s, re.M)
        expect = MODULES[:len(mods)]
        if mods != expect:
            fails.append("导图模块顺序/编号异常：%s" % "".join(mods))
        heads = set(re.findall(r"^#### (.+)$", s, re.M))
        links = set(re.findall(r"\[\[#(.+?)\]\]", s))
        dead = sorted(links - heads)
        if dead:
            warns.append("导图失效内链 %d 条：%s" % (len(dead), "、".join(dead[:4])))
        stats["mindmap_cn"] = cn(s)
    elif a.mindmap:
        fails.append("导图不存在：%s" % a.mindmap)

    if a.graph and os.path.exists(a.graph):
        h = rd(a.graph)
        n = html_cn(h)
        stats["graph_cn"] = n
        # v3：总字数是上限，不是下限
        if n > 15000:
            fails.append("图谱中文字 %d > 15000 硬上限（主线要短、细节进折叠，别靠扩写）" % n)
        elif n > 12000:
            warns.append("图谱中文字 %d 接近 15000 上限（可接受，确认主线是否仍清晰）" % n)
        elif n < a.min_graph:
            warns.append("图谱中文字 %d 低于 %d 下限——疑似速查版（不阻断，需在汇报里说明）"
                         % (n, a.min_graph))
        # 主线字数（排除 <details> 折叠内容）
        h_main = re.sub(r"<details[\s\S]*?</details>", " ", h)
        n_main = html_cn(h_main)
        stats["graph_main_cn"] = n_main
        if n_main < 3800:
            warns.append("图谱主线 %d 字 < 3800——主线太薄，读者抓不到全书" % n_main)
        elif n_main > 7000:
            warns.append("图谱主线 %d 字 > 7000——主线过长，考虑把细节移入折叠" % n_main)
        left = re.findall(r"<!--B:([A-Za-z0-9_-]+)-->", h)
        if left:
            fails.append("图谱残留占位符 %d 个：%s" % (len(left), ",".join(left[:6])))
        left2 = re.findall(r"<!--(?:SEC|SEG|M)\d*-->", h)
        if left2:
            fails.append("图谱残留旧式占位符 %d 个" % len(left2))
        for tag in ("div", "section", "figure"):
            o = len(re.findall(r"<%s[\s>]" % tag, h))
            c = len(re.findall(r"</%s>" % tag, h))
            if o != c:
                fails.append("标签不配对 <%s> 开%d 闭%d" % (tag, o, c))
        if re.search(r'<(?:script|link|img)[^>]+(?:src|href)\s*=\s*["\']https?://', h, re.I):
            fails.append("存在外部资源引用（零外链要求）")
        if re.search(r'<a[^>]+href\s*=\s*["\']https?://', h, re.I):
            warns.append("正文含外部链接（确认无误即可）")
        if not re.search(r'<meta[^>]+name\s*=\s*["\']viewport', h, re.I):
            fails.append("缺 viewport meta")
        if "prefers-reduced-motion" not in h:
            warns.append("未处理 prefers-reduced-motion")
        if not re.search(r"@media[^{]*max-width", h):
            warns.append("没有响应式断点")
        qs = re.findall(r'<div class="q[^"]*"><p>(.*?)</p>', h)
        dup = [q for q in set(qs) if qs.count(q) > 1]
        if dup:
            warns.append("重复金句 %d 条：%s" % (len(dup), "、".join(d[:12] for d in dup[:3])))
        stats["graph_kb"] = kb(a.graph)
        stats["svg"] = h.count("<svg")
    elif a.graph:
        fails.append("图谱不存在：%s" % a.graph)

    # v3：讲稿 → 图谱 的整段搬运检测（≥20字且相似度≥0.6 视为搬运）
    if a.lecture and a.graph and os.path.exists(a.lecture) and os.path.exists(a.graph):
        import difflib
        lec_sents = split_sents(rd(a.lecture))
        g_text = html_text(rd(a.graph))
        g_norm_all = re.sub(r"\s+", "", g_text)
        g_norm = [re.sub(r"\s+", "", s) for s in split_sents(g_text, 15)]
        moved = 0
        for s in lec_sents:
            if s[:20] in g_norm_all:
                moved += 1
                continue
            for gs in g_norm:
                if abs(len(gs) - len(s)) > 15:
                    continue
                if difflib.SequenceMatcher(None, s, gs).ratio() >= 0.6:
                    moved += 1
                    break
        stats["moved_from_lecture"] = moved
        if moved > 12:
            fails.append("图谱有 %d 处整段搬运讲稿（≥20字且相似度≥0.6），上限 12——改写或折叠" % moved)
        elif moved > 5:
            warns.append("图谱有 %d 处疑似搬运讲稿，建议改写或折叠" % moved)

    for w in warns:
        print("WARN " + w)
    for f in fails:
        print("FAIL " + f)
    print("CHECK %s  讲稿%d字 / 导图%d字 / 图谱%d字 / %dKB / %dSVG  (%d fail, %d warn)"
          % ("PASS" if not fails else "NOT-PASS",
             stats.get("lecture_cn", 0), stats.get("mindmap_cn", 0),
             stats.get("graph_cn", 0), stats.get("graph_kb", 0), stats.get("svg", 0),
             len(fails), len(warns)))
    if a.report:
        wr(a.report, json.dumps({"stats": stats, "fails": fails, "warns": warns},
                                ensure_ascii=False, indent=1) + "\n")
    return 1 if fails else 0


# ---------------------------------------------------------------- fix-vault-meta

def cmd_fix_vault_meta(a):
    short = re.sub(r'[\\/:*?"<>|]', "", a.title).strip().strip("《》").strip()[:10]
    vault = a.vault or os.environ.get("OBSIDIAN_VAULT") or os.path.join(
        os.path.expanduser("~"), "Documents", "Knowledge")
    paths = [
        os.path.join(vault, "讲书稿", "《%s》讲书逐字稿.md" % short),
        os.path.join(vault, "思维导图", "《%s》思维导图.md" % short),
    ]
    fixed, skipped = 0, []
    for p in paths:
        if not os.path.exists(p):
            skipped.append(os.path.basename(p))
            continue
        s = rd(p)
        new, n = re.subn(r"^书名: .*$", "书名: 《%s》" % a.title, s, count=1, flags=re.M)
        if n and new != s:
            wr(p, new)
            fixed += 1
    print("OK fix-vault-meta  修正 %d 份；未找到 %d 份%s"
          % (fixed, len(skipped), ("：" + "、".join(skipped)) if skipped else ""))
    return 0


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="批量落盘 / 骨架生成 / 一次性质检")
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("init-graph")
    g.add_argument("--graph", required=True)
    g.add_argument("--title", required=True)
    g.add_argument("--blocks", default=None, help="id:显示名|id:显示名|…（与 --preset 二选一）")
    g.add_argument("--preset", choices=sorted(PRESETS), default=None,
                   help="预设区块清单（essence = v3 速读版 11 区块）；给了 --preset 可省略 --blocks")
    g.add_argument("--css", default=DEFAULT_CSS)
    g.add_argument("--js", default=DEFAULT_JS)

    f = sub.add_parser("fill")
    f.add_argument("--pack", required=True)
    f.add_argument("--lecture")
    f.add_argument("--mindmap")
    f.add_argument("--graph")
    f.add_argument("--mode", choices=("replace", "append"), default="replace")
    f.add_argument("--title", default="", help="完整书名，用于自动生成 frontmatter")
    f.add_argument("--author", default="")
    f.add_argument("--tags", default="")
    f.add_argument("--final", action="store_true", help="写完后立刻跑完整质检")
    f.add_argument("--min-lecture", type=int, default=22500)
    f.add_argument("--min-graph", type=int, default=3800)
    f.add_argument("--report")

    c = sub.add_parser("check")
    c.add_argument("--lecture")
    c.add_argument("--mindmap")
    c.add_argument("--graph")
    c.add_argument("--min-lecture", type=int, default=22500)
    c.add_argument("--min-graph", type=int, default=3800)
    c.add_argument("--report")

    v = sub.add_parser("fix-vault-meta")
    v.add_argument("--title", required=True, help="完整书名")
    v.add_argument("--vault")

    a = ap.parse_args()
    try:
        return {
            "init-graph": cmd_init_graph,
            "fill": cmd_fill,
            "check": cmd_check,
            "fix-vault-meta": cmd_fix_vault_meta,
        }[a.cmd](a)
    except (ValueError, OSError) as e:
        print("FAIL %s: %s" % (type(e).__name__, e))
        return 2


if __name__ == "__main__":
    sys.exit(main())

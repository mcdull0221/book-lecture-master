#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""graph_audit.py — 知识图谱交付前自检（v5 QA Gate）

只检查「机器能判死、且肉眼容易漏」的问题：
  1. #models 精讲卡数量 0–5、每卡五要素齐（什么时候用/怎么做/职场演练+生活演练/什么时候别用）
  1.5 每个 #think 区块必须有 .transfer 双栏迁移卡（职场迁移 + 生活迁移）
  2. 正文宣称的「N 个/ N 模型 / N 方法论」是否与实际一致；M 编号不得超出实际卡数
  3. 索引区块列的每一条，正文（非索引区块）里是否有对应文字
  4. 是否引用了已删除的骨架类名（statue/david/cal/crowd/hero__grid/.net*）
  5. 每个区块折叠外的 <p> 段数是否 ≤3
  6. 金句数是否 ≤8、无重复
  7. 与提炼层（--essence）交叉核对：模型数一致、卡片编号真实存在
  8. 死类名扫描含 modes/adv-only 系——v5.2 已删除双模式，任何残留都会 FAIL

v5 变更：Canvas 三层泳道关系图（netData/孤立节点/可画边占比/关系数校验/
open(other.id) 检查）已随骨架整体删除，对应检查一并移除。

用法：
  python scripts/graph_audit.py --graph 书_知识图谱.html
  python scripts/graph_audit.py --graph x.html --essence x_图谱提炼.md
退出码 0 = 无 FAIL；1 = 有 FAIL。
"""
import argparse
import os
import re
import sys

CN = re.compile(r"[\u4e00-\u9fff]")
# 方法论精讲卡的四要素（类名见 assets/sample/骨架类名清单.md 三·五）
MODEL_PARTS = ("model__when", "model__steps", "model__egs", "model__stop")
NUM_CN = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6,
          "七": 7, "八": 8, "九": 9, "十": 10}




def cn_num(t):
    """一 / 十二 / 二十 / 三十九 → int"""
    t = t.strip()
    if t.isdigit():
        return int(t)
    if t in NUM_CN:
        return NUM_CN[t]
    if t.startswith("十"):
        return 10 + NUM_CN.get(t[1:], 0)
    if "十" in t:
        a, _, b = t.partition("十")
        return NUM_CN.get(a, 0) * 10 + (NUM_CN.get(b, 0) if b else 0)
    return None


def strip_tags(h):
    t = re.sub(r"<script[\s\S]*?</script>", " ", h)
    t = re.sub(r"<style[\s\S]*?</style>", " ", t)
    t = re.sub(r"<[^>]+>", " ", t)
    return t


def cn_count(t):
    return len(CN.findall(t))


def sections(html):
    out = []
    for m in re.finditer(r'<section[^>]*id="([A-Za-z0-9_-]+)"[^>]*>([\s\S]*?)</section>', html):
        out.append((m.group(1), m.group(2)))
    return out


def grab_div(html, start):
    """从 start（某个 <div ...> 的起点）按深度配平取整个 div，返回 (inner, end)。"""
    m = re.match(r"<div\b[^>]*>", html[start:])
    if not m:
        return "", start
    i = start + m.end()
    pat = re.compile(r"<div\b|</div>")
    d = 1
    for mm in pat.finditer(html, i):
        d += -1 if mm.group(0).startswith("</") else 1
        if d == 0:
            return html[i:mm.start()], mm.end()
    return html[i:], len(html)


def model_cards(html):
    """取出 #models 容器里的精讲卡（按开标签切开，返回 [(编号或None, 卡片段)]）。"""
    m = re.search(r'<div[^>]*class="[^"]*\bmodels\b[^"]*"[^>]*>', html)
    if not m:
        return []
    inner, _ = grab_div(html, m.start())
    chunks = re.split(r'(?=<(?:article|div)\b[^>]*class="[^"]*\bmodel\b[^"]*")', inner)
    cards = []
    for c in chunks[1:]:
        no = re.match(r'<(?:article|div)\b[^>]*class="[^"]*\bmodel\b[^"]*"', c)
        mid = None
        head = re.search(r'class="model__no"[^>]*>\s*(M\d+)', c) or \
            re.search(r'\b(M\d+)\b', re.sub(r"<[^>]+>", " ", c[:400]))
        if head:
            mid = head.group(1)
        cards.append((mid, c))
    return cards


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", required=True)
    ap.add_argument("--essence", default="")
    ap.add_argument("--max-p", type=int, default=3, help="每区块折叠外段落上限")
    ap.add_argument("--max-quotes", type=int, default=8)
    args = ap.parse_args()

    if not os.path.isfile(args.graph):
        print("FAIL 文件不存在：%s" % args.graph)
        return 1
    html = open(args.graph, encoding="utf-8").read()

    fails, warns, oks = [], [], []

    # ---------- 1. 方法论精讲卡 ----------
    cards = model_cards(html)
    n = len(cards)
    if n > 5:
        fails.append("精讲卡 %d 张 > 上限 5（宁缺毋滥：比喻/概念/态度不算方法论，先回 B2 合并）" % n)
    elif n == 0:
        oks.append("精讲卡 0 张（观念书合法形态：#models 只放一句提示，首屏页脚不出现模型数）")
    else:
        oks.append("精讲卡 %d 张（0–5 区间内）" % n)
    lacks = []
    for mid, c in cards:
        miss = [p for p in MODEL_PARTS if p not in c]
        if miss:
            lacks.append("%s缺%s" % (mid or "?", "、".join(x.replace("model__", "") for x in miss)))
        for lab in ("职场演练", "生活演练"):
            if lab not in c:
                lacks.append("%s缺%s" % (mid or "?", lab))
        if "model__steps" in c:
            sm = re.search(r'<ol[^>]*class="[^"]*model__steps[^"]*"[^>]*>([\s\S]*?)</ol>', c)
            if sm:
                k = len(re.findall(r"<li[\s>]", sm.group(1)))
                if not (2 <= k <= 4):
                    fails.append("%s 步骤 %d 条，应为 2–4" % (mid or "?", k))
    if lacks:
        fails.append("精讲卡四要素不全：%s（什么时候用/怎么做/例子/什么时候别用）" % "；".join(lacks[:6]))
    elif cards:
        oks.append("每张精讲卡四要素齐全")

    # ---------- 2. 宣称数字 vs 实际 ----------
    secs = sections(html)  # 提前取区块，供编号越界与 .transfer 检查使用
    body = strip_tags(html)
    # 方法论 / 模型 数量：宣称必须等于实际卡数（0 张卡时不允许出现「N 个」宣称）
    claim_pat = r"([0-9]{1,2}|[一二两三四五六七八九十]{1,3})\s*个?\s*(?:核心)?(?:方法论|方法|模型)"
    claimed = set()
    for mm in re.finditer(claim_pat, body):
        g = mm.group(1)
        if len(g) == 2 and g.startswith("0"):
            continue  # 「05 核心方法论」这类区块序号，不是数量宣称
        v = cn_num(g)
        if v is not None:
            claimed.add(v)
    if claimed:
        wrong = [c for c in claimed if c != n]
        if wrong:
            fails.append("正文宣称「%s 个方法论/模型」，实际精讲卡 %d 张——数字不一致"
                         % ("、".join(str(w) for w in sorted(wrong)), n))
        else:
            oks.append("宣称 %d 个方法论，与实际精讲卡一致" % n)
    # 旧版关系图残留：任何「N 条…关系/连线/咬合」的宣称都属 Canvas 时代遗产
    REL = r"(?:关系|连线|因果链|咬合)"
    stale = [mm.group(0).strip() for mm in
             re.finditer(r"[0-9]{1,2}\s*条?[\u4e00-\u9fa5]{0,6}?" + REL, body)]
    if stale:
        fails.append("仍是关系图时代的数字宣称（v5 已无关系边）：%s——改成方法论数或删掉"
                     % "、".join(list(dict.fromkeys(stale))[:6]))
    # 模型编号不得超出实际卡数：只有 3 张卡却出现 M4–M8，属旧编号残留
    valid_ids = {"M%d" % i for i in range(1, n + 1)} if n else set()
    found_ids = sorted({x for x in re.findall(r"M\d+", body) if n == 0 or x not in valid_ids},
                       key=lambda s: int(s[1:]))
    if found_ids:
        fails.append("正文出现超出精讲卡数量的模型编号：%s（实际仅 %d 张卡）"
                     % ("、".join(found_ids[:10]), n))
    elif n and re.search(r"M\d+", body):
        oks.append("正文模型编号均在 M1–M%d 范围内" % n)

    # 每个 #think 区块必须有 .transfer 双栏迁移卡（职场迁移 + 生活迁移）
    miss_tr = [sid for sid, b in secs
               if sid.startswith("think")
               and ('class="transfer' not in b or "职场迁移" not in b or "生活迁移" not in b)]
    if miss_tr:
        fails.append("%s 缺 .transfer 双栏迁移卡（职场迁移 + 生活迁移，替代旧 .action-bar 口号）"
                     % "、".join(miss_tr))
    elif any(sid.startswith("think") for sid, _ in secs):
        oks.append("每个 #think 区块都有 .transfer 双栏迁移卡")

    for label, pat in (("案例", r"([0-9]{1,2}|[一二两三四五六七八九十]{1,3})\s*个\s*案例"),):
        c2 = set()
        for mm in re.finditer(pat, body):
            v = cn_num(mm.group(1))
            if v:
                c2.add(v)
        actual = len(re.findall(r'class="[^"]*\bcase\b', html))
        if c2 and actual:
            wrong = [c for c in c2 if c != actual and c >= 2]
            if wrong:
                fails.append("正文宣称「%s 个%s」，实际 %d——数字不一致"
                             % ("、".join(str(w) for w in sorted(wrong)), label, actual))
            else:
                oks.append("宣称 %d 个%s，与实际一致" % (actual, label))

    # ---------- 3. 索引 vs 正文 ----------
    secs = sections(html)
    idx = next((b for sid, b in secs if sid in ("index", "appendix")), None)
    if idx:
        main_txt = " ".join(strip_tags(b) for sid, b in secs if sid not in ("index", "appendix"))
        main_txt = re.sub(r"\s+", "", main_txt)
        SKIP = {"模型", "方法论", "概念", "案例", "三屏", "回来查", "索引", "只剩索引", "不重述定义",
                "按层找模型", "三屏之外", "第一屏", "第二屏", "第三屏", "定义", "名字",
                "解释在上面", "名字在这里", "只给名字", "名字和去处", "不重述"}
        raw = re.findall(r">([^<>]{2,16})<", idx)
        cand = []
        for x in raw:
            t0 = re.sub(r"\s+", "", x)
            t0 = t0.strip("·/、|—- ")
            if not t0 or not CN.search(t0) or t0 in SKIP:
                continue
            if re.fullmatch(r"[0-9]+", t0):
                continue
            if re.search(r"[。，；：！？]", t0):
                continue  # 句子/说明文字，不是索引条目
            if re.fullmatch(r"(模型|方法论|概念|案例|三屏|第一屏|第二屏|第三屏)[·\s]*[0-9]*", t0):
                continue  # 分组标题
            cand.append(t0)
        missing = []
        for txt in cand:
            core = re.sub(r"M\d+", "", txt).strip()
            tests = {core}
            if len(core) > 4:
                tests.add(core[:4])
            if len(core) > 6:
                tests.add(core[:6])
            tests |= {p for p in re.split(r"[\s·/]+", core) if len(p) >= 2}
            if not any(t and t in main_txt for t in tests):
                missing.append(txt)
        missing = list(dict.fromkeys(missing))
        items = cand
        if missing:
            fails.append("索引里有 %d 条在正文找不到：%s"
                         % (len(missing), "、".join(missing[:6])))
        elif items:
            oks.append("索引 %d 条均能在正文回溯" % len(items))


    # ---------- 4. 死类名 ----------
    dead = []
    for cls in ("statue", "statue__cap", "david-fill", "david-edge", "stone-line",
                "hero__grid", "chip", "crowd2", "crowd10", "net", "net__node",
                "modes__tab", "modes__hint", "adv-only", "basic-only",
                "net__stage", "net__card", "netData", "model__def", "model__idx", "model__one"):
        if re.search(r'class="[^"]*\b%s\b' % re.escape(cls), html) or \
           ('id="%s"' % cls) in html:
            dead.append(cls)
    if re.search(r'class="[^"]*\bcal\b', html):
        dead.append("cal")
    if dead:
        fails.append("引用了已删除的骨架类名/数据契约：%s（不会有任何样式或渲染，属模板残留）"
                     % "、".join(dead))

    # ---------- 4.5 裸奔元素：区块内容必须包在 .wrap 内 ----------
    blocks = re.findall(r'<section\b[^>]*id="([A-Za-z0-9_-]+)"[^>]*>([\s\S]*?)</section>', html)
    blocks += [("foot", x) for x in re.findall(r'<footer\b[^>]*>([\s\S]*?)</footer>', html)]
    naked = []
    for sid, b in blocks:
        w = re.search(r'<div[^>]*class="[^"]*\bwrap\b', b)
        if not w:
            if re.search(r"<(div|p)\b", b):
                naked.append(sid + "(无 .wrap)")
            continue
        i = w.start()
        d, tail = 0, ""
        for mm in re.finditer(r"<div\b|</div>", b[i:]):
            d += 1 if mm.group(0).startswith("<div") else -1
            if d == 0:
                tail = b[i + mm.end():]
                break
        tail = re.sub(r"<script[\s\S]*?</script>", "", tail)
        if re.search(r"<(div|p|ul|details|section)\b", tail):
            naked.append(sid)
    if naked:
        fails.append("区块内容漏在 .wrap 外：%s——宽屏会顶到屏幕左右边缘，破坏居中栏宽"
                     % "、".join(naked[:8]))
    else:
        oks.append("区块内容均在 .wrap 内")

    # ---------- 5. 段落瀑布 ----------
    over = []
    for sid, b in secs:
        plain = re.sub(r"<details[\s\S]*?</details>", " ", b)
        pn = len(re.findall(r'<p(?![^>]*class="[^"]*(?:claim|lead))[\s>]', plain))
        if pn > args.max_p:
            over.append("%s=%d" % (sid, pn))
    if over:
        fails.append("折叠外段落超过 %d 段：%s（改结构化卡片或下沉 details）"
                     % (args.max_p, "、".join(over)))
    else:
        oks.append("各区块折叠外段落均 ≤%d" % args.max_p)

    # ---------- 6. 金句 ----------
    qs = re.findall(r'<div class="q[^"]*"[^>]*>([\s\S]*?)</div>', html)
    qtxt = [re.sub(r"\s+", "", strip_tags(q)) for q in qs]
    qtxt = [q for q in qtxt if q]
    if len(qtxt) > args.max_quotes:
        fails.append("金句 %d 条 > %d 上限（少量代表性即可）" % (len(qtxt), args.max_quotes))
    else:
        oks.append("金句 %d 条（上限 %d）" % (len(qtxt), args.max_quotes))
    dupq = sorted({q for q in qtxt if qtxt.count(q) > 1})
    if dupq:
        fails.append("金句重复：%s" % "、".join(d[:14] for d in dupq[:3]))

    # ---------- 7. 提炼层交叉核对 ----------
    if args.essence and os.path.isfile(args.essence):
        es = open(args.essence, encoding="utf-8").read()
        es_ids = re.findall(r"^###\s+(M\d+)", es, re.M)
        zero_book = "本书以观念启发为主" in es
        if zero_book and cards:
            fails.append("提炼层为 0 模型（观念书），图上却有 %d 张精讲卡——删卡或回改提炼层" % len(cards))
        if es_ids and not zero_book:
            if len(es_ids) != len(cards):
                fails.append("提炼层有 %d 个模型，图上 %d 张精讲卡——数量不一致"
                             % (len(es_ids), len(cards)))
            else:
                oks.append("提炼层 %d 个模型与精讲卡一一对应" % len(es_ids))
            card_ids = [mid for mid, _ in cards if mid]
            fake = [mid for mid in card_ids if mid not in es_ids]
            if fake:
                fails.append("精讲卡编号 %s 不在提炼层模型清单里（不得自创）" % "、".join(fake))
        if es_ids and zero_book:
            fails.append("提炼层既写了「观念书无方法论」又列出 %d 个 M 模型——自相矛盾" % len(es_ids))

    # ---------- 输出 ----------
    print("=" * 62)
    print("图谱交付自检  %s" % os.path.basename(args.graph))
    print("=" * 62)
    for o in oks:
        print("  [ OK ] %s" % o)
    for w in warns:
        print("  [WARN] %s" % w)
    for f in fails:
        print("  [FAIL] %s" % f)
    print("-" * 62)
    print("结果：%d FAIL / %d WARN / %d OK%s"
          % (len(fails), len(warns), len(oks), "" if fails else "  → 可以交付"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

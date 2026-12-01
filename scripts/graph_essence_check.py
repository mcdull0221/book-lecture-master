#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""graph_essence_check.py — 校验图谱提炼层（<书名>_图谱提炼.md）。

检查项与 references/graph-essence.md 第四节一致：
  · 七个必需节齐全
  · 总中文字数 ≤6000
  · 核心命题 1 条 / ≤40 字
  · 关键词 3 个 / 各 ≤8 字
  · 核心思想 3–5 条 / 每条七字段齐 / 职场迁移·生活迁移 各 25–90 字（瞬间→惯性→破局）
  · 模型清单 0–5 个 / 每个五要素齐（什么时候用/怎么做/职场例子/生活例子/什么时候别用）
    · 0 个模型合法：须写「本书以观念启发为主，无独立可复用方法论。」
  · 方法论顺序（可选）：写了则 M{n} 必须存在且模型数 ≥2
  · 金句 5–8 条 / 原文 ≤60 / 有注解
  · 代表案例 3–5 个 / 每个 ≤150 字 / 五要素齐
  · 概念词典 概念名唯一 / 定义 ≤30 字

用法：
    python graph_essence_check.py --essence "<书名>_图谱提炼.md" [--report _essence_report.md]

退出码：
    0 通过（可能含 WARN）
    1 存在 FAIL
    2 参数 / 文件错误
"""

import argparse
import os
import re
import sys

CJK = re.compile(r'[\u4e00-\u9fff\u3400-\u4dbf]')
REQUIRED = ['核心命题', '关键词', '核心思想', '模型清单', '金句', '代表案例', '概念词典']
ZERO_MODEL_LINE = '本书以观念启发为主，无独立可复用方法论'


def cn(s):
    return len(CJK.findall(s or ''))


def clean(s):
    return re.sub(r'\s+', '', s or '')


def split_sections(text):
    secs, cur, buf = {}, None, []
    for line in text.split('\n'):
        m = re.match(r'^##\s+(.+?)\s*$', line)
        if m:
            if cur is not None:
                secs[cur] = '\n'.join(buf)
            cur, buf = clean(m.group(1)), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        secs[cur] = '\n'.join(buf)
    return secs


def entities(body):
    """按 ### 切实体，返回 [(id, title, text)]；id = 标题第一个空白前的 token。"""
    out, cur_id, cur_title, buf = [], None, None, []
    for line in (body or '').split('\n'):
        m = re.match(r'^###\s+(.+?)\s*$', line)
        if m:
            if cur_id is not None:
                out.append((cur_id, cur_title, '\n'.join(buf)))
            raw = m.group(1).strip()
            toks = raw.split()
            cur_id = toks[0] if toks else clean(raw)
            cur_title, buf = clean(raw), []
        elif cur_id is not None:
            buf.append(line)
    if cur_id is not None:
        out.append((cur_id, cur_title, '\n'.join(buf)))
    return out


# 规范样例（graph-essence.md 3.7）是单行斜杠分隔：
#   - 谁：一个上班族 / 处境：早高峰被人踩了一脚 / 转折：… / 结果：… / 说明：…
# 只在「/ 后面紧跟 短键 + 冒号」时才切，避免把 `20 万/年`、`他 / 她` 误切。
FIELD_SPLIT = re.compile(r'\s*/\s*(?=[^：:]{1,10}[：:])')


def fields(text):
    """解析 `- 键：值` 字段。同时兼容「一行一个字段」与「单行斜杠分隔」两种写法。"""
    d = {}
    for line in (text or '').split('\n'):
        m = re.match(r'^\s*[-*]\s*(.+?)\s*$', line)
        if not m:
            continue
        for part in FIELD_SPLIT.split(m.group(1)):
            mm = re.match(r'^([^：:]{1,10})[：:]\s*(.+?)\s*$', part)
            if mm:
                d.setdefault(clean(mm.group(1)), mm.group(2).strip())
    return d


def bullets(body):
    out = []
    for ln in (body or '').split('\n'):
        m = re.match(r'^\s*[-*]\s+(.+)$', ln)
        if m:
            out.append(m.group(1).strip())
    return out


def main():
    ap = argparse.ArgumentParser(description='校验图谱提炼层')
    ap.add_argument('--essence', required=True, help='<书名>_图谱提炼.md 路径')
    ap.add_argument('--report', default=None, help='把报告写入文件（可选）')
    a = ap.parse_args()

    if not os.path.isfile(a.essence):
        print('❌ 文件不存在：%s' % a.essence, file=sys.stderr)
        return 2
    text = open(a.essence, encoding='utf-8').read()
    secs = split_sections(text)

    oks, warns, fails = [], [], []

    def fail(msg):
        fails.append(msg)

    def warn(msg):
        warns.append(msg)

    # 1. 必需节
    missing = [s for s in REQUIRED if s not in secs]
    if missing:
        fail('缺少必需节：%s' % '、'.join(missing))
    else:
        oks.append('七个必需节齐全')

    # 2. 总量
    total = cn(text)
    if total > 6000:
        fail('提炼单总字数 %d > 6000（这份文件的天敌是变长）' % total)
    else:
        oks.append('总字数 %d ≤ 6000' % total)

    # 3. 核心命题
    prop_raw = secs.get('核心命题', '')
    prop = ''
    for ln in prop_raw.split('\n'):
        s = ln.strip().lstrip('>').strip()
        if s:
            prop = s
            break
    if not prop:
        fail('核心命题为空')
    elif cn(prop) > 40:
        fail('核心命题 %d 字 > 40' % cn(prop))
    elif prop.startswith(('本书', '作者认为', '该书')):
        fail('核心命题像摘要不像主张：%s' % prop[:20])
    else:
        oks.append('核心命题 %d 字' % cn(prop))

    # 4. 关键词
    kws = bullets(secs.get('关键词', ''))
    if len(kws) != 3:
        fail('关键词应为 3 个，实际 %d 个' % len(kws))
    else:
        bad = [k for k in kws if cn(k) > 8]
        if bad:
            fail('关键词超 8 字：%s' % '、'.join(bad))
        else:
            oks.append('关键词 3 个')

    # 5. 核心思想
    ideas = entities(secs.get('核心思想', ''))
    if not (3 <= len(ideas) <= 5):
        fail('核心思想应为 3–5 条，实际 %d 条' % len(ideas))
    else:
        oks.append('核心思想 %d 条' % len(ideas))
    need_idea = ['大白话', '类比', '职场迁移', '生活迁移', '案例', '位置', '支撑方法论']
    for iid, title, body in ideas:
        f = fields(body)
        lack = [k for k in need_idea if k not in f]
        if '支撑模型' in f and '支撑方法论' not in f:
            fail('%s 字段名应为「支撑方法论」（旧名「支撑模型」已改）' % iid)
            lack = [k for k in lack if k != '支撑方法论']
        if lack:
            fail('%s 缺字段：%s' % (iid, '、'.join(lack)))
        if '大白话' in f and cn(f['大白话']) > 40:
            fail('%s 大白话 %d 字 > 40' % (iid, cn(f['大白话'])))
        if '类比' in f and cn(f['类比']) > 50:
            fail('%s 类比 %d 字 > 50' % (iid, cn(f['类比'])))
        if '迁移' in f and '职场迁移' not in f and '生活迁移' not in f:
            fail('%s 仍在用旧字段「迁移」——已拆成「职场迁移」+「生活迁移」两个必填字段' % iid)
        for k in ('职场迁移', '生活迁移'):
            if k in f:
                n = cn(f[k])
                if n < 25:
                    fail('%s %s 只有 %d 字——像口号不像迁移，要写全「具体瞬间 → 惯性反应 → 破局」'
                         % (iid, k, n))
                elif n > 90:
                    fail('%s %s %d 字 > 90（留细节给讲稿）' % (iid, k, n))
        if cn(body) > 360:
            warn('%s 整条 %d 字 > 360' % (iid, cn(body)))

    # 6. 模型清单（0–5，宁缺毋滥）
    models = entities(secs.get('模型清单', ''))
    model_body = secs.get('模型清单', '')
    if len(models) > 5:
        fail('模型清单 %d 个 > 上限 5（超过说明在凑数，先合并同类项；'
             '比喻/概念/态度不算模型，见 graph-essence.md 3.4）' % len(models))
    if not models:
        if ZERO_MODEL_LINE not in clean(model_body):
            fail('模型清单为 0 个时，必须写明：「%s。」' % ZERO_MODEL_LINE)
        else:
            oks.append('模型 0 个（本书以观念启发为主，无独立可复用方法论——合法，图谱 #models 只放一句提示）')
    else:
        oks.append('模型 %d 个（0–5 区间内）' % len(models))
    need_model = ['什么时候用', '怎么做', '职场例子', '生活例子', '什么时候别用', '位置']
    for mid, title, body in models:
        f = fields(body)
        old_names = {'定义', '解决', '前置', '步骤'}
        hit_old = [k for k in old_names if k in f]
        if hit_old and '怎么做' not in f:
            fail('%s 仍在用旧字段 %s——已改为五要素：什么时候用/怎么做/职场例子/生活例子/什么时候别用'
                 % (mid, '、'.join(hit_old)))
        if '举个例子' in f and '职场例子' not in f and '生活例子' not in f:
            fail('%s 仍在用旧字段「举个例子」——已拆成「职场例子」+「生活例子」两个必填字段' % mid)
        lack = [k for k in need_model if k not in f]
        if lack:
            fail('%s 缺字段：%s（什么时候别用必须写）' % (mid, '、'.join(lack)))
        if '什么时候用' in f and cn(f['什么时候用']) > 40:
            fail('%s 触发场景 %d 字 > 40' % (mid, cn(f['什么时候用'])))
        if '怎么做' in f:
            steps = [s for s in re.split(r'[；;]', f['怎么做']) if s.strip()]
            if '书中未给步骤' not in f['怎么做'] and not (2 <= len(steps) <= 4):
                fail('%s 步骤 %d 条，应为 2–4（分号分隔；书里只有原则就写「书中未给步骤」）'
                     % (mid, len(steps)))
        for k in ('职场例子', '生活例子'):
            if k in f:
                n = cn(f[k])
                if n < 25:
                    fail('%s %s 只有 %d 字——要按步骤写完整套用过程' % (mid, k, n))
                elif n > 80:
                    fail('%s %s %d 字 > 80（留细节给讲稿）' % (mid, k, n))
        if '什么时候别用' in f and cn(f['什么时候别用']) > 40:
            fail('%s 边界 %d 字 > 40' % (mid, cn(f['什么时候别用'])))

    # 7. 方法论顺序（可选）
    order_line = ''
    for ln in model_body.split('\n'):
        if '→' in ln and '（顺序' in ln:
            order_line = ln
            break
    if order_line:
        ids = re.findall(r'M\d+', order_line)
        model_ids = {m[0] for m in models}
        dangling = [i for i in ids if i not in model_ids]
        if dangling:
            fail('方法论顺序引用了不存在的模型：%s' % '、'.join(dangling))
        elif len(models) < 2:
            fail('模型不足 2 个时不应写方法论顺序')
        else:
            oks.append('方法论顺序 %s' % ' → '.join(ids))

    # 8. 金句
    quotes = bullets(secs.get('金句', ''))
    if not (5 <= len(quotes) <= 8):
        fail('金句应为 5–8 条，实际 %d 条' % len(quotes))
    else:
        oks.append('金句 %d 条' % len(quotes))
    for q in quotes:
        if '注解' not in q and '——' not in q and '--' not in q:
            fail('金句缺注解：%s' % q[:20])
        raw = re.split(r'——|--', q)[0]
        raw = raw.strip().strip('「」“”" ')
        if cn(raw) > 60:
            fail('金句原文 %d 字 > 60：%s' % (cn(raw), raw[:16]))

    # 9. 代表案例
    cases = entities(secs.get('代表案例', ''))
    if not (3 <= len(cases) <= 5):
        fail('代表案例应为 3–5 个，实际 %d 个' % len(cases))
    else:
        oks.append('代表案例 %d 个' % len(cases))
    need_case = ['谁', '处境', '转折', '结果', '说明']
    for cid, title, body in cases:
        f = fields(body)
        lack = [k for k in need_case if k not in f]
        if lack:
            fail('%s 缺要素：%s' % (cid, '、'.join(lack)))
        if cn(body) > 150:
            fail('%s 整卡 %d 字 > 150' % (cid, cn(body)))

    # 10. 概念词典
    dict_lines = bullets(secs.get('概念词典', ''))
    seen = {}
    for ln in dict_lines:
        m = re.match(r'^([^：:]{1,20})[：:](.+)$', ln.strip())
        if not m:
            fail('概念词典格式不符：%s' % ln[:24])
            continue
        name = clean(m.group(1))
        definition = re.sub(r'（首次[:：].*?）|\(首次[:：].*?\)', '', m.group(2)).strip()
        if name in seen:
            fail('概念「%s」被定义了 2 次（定义权只归概念词典一处）' % name)
        else:
            seen[name] = definition
        if cn(definition) > 30:
            fail('概念「%s」定义 %d 字 > 30' % (name, cn(definition)))
    if not dict_lines:
        fail('概念词典为空')
    else:
        oks.append('概念 %d 条，名唯一' % len(seen))

    # 输出
    lines = ['=' * 60, '图谱提炼层校验：%s' % os.path.basename(a.essence), '=' * 60]
    for o in oks:
        lines.append('  [ OK ] %s' % o)
    for w in warns:
        lines.append('  [WARN] %s' % w)
    for f in fails:
        lines.append('  [FAIL] %s' % f)
    lines.append('-' * 60)
    if fails:
        lines.append('结果：不通过（%d 项失败 / %d 项提醒）——修正后再进阶段 F' % (len(fails), len(warns)))
    else:
        lines.append('结果：通过（%d 项提醒）' % len(warns))
    report = '\n'.join(lines)
    print(report)
    if a.report:
        open(a.report, 'w', encoding='utf-8').write(report + '\n')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())

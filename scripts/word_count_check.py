#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
word_count_check.py — 校验讲书逐字稿的字数与折算讲书时长。

用法：
    python word_count_check.py --script "<逐字稿.md>" [--minutes 90] [--wpm 250]

逻辑：
    1. 剔除 Markdown 标记（标题/加粗/斜体/链接/代码块/引用/列表/表格等）后统计中文字数。
    2. 按语速折算时长（默认 250 字/分钟，区间 220–260 字/分钟）。
    3. 门槛：中文字数 >= minutes * wpm（90 分钟 @250 = 22500 字）。
    4. 达标退出码 0，未达标退出码 1（打印差距与扩写建议）。

重要：本脚本只校验**下限**，不设字数上限。
    写长了永远合格——超过门槛多少都不会判不合格。讲书的目标是「把书讲清楚」，
    时长与字数服从内容，不是需要控制的指标。

说明：讲书逐字稿以中文为主，故以「汉字数」为统计口径（不含标点、英文、数字）。
"""

import argparse
import re
import sys

_CJK_RE = re.compile(r'[\u4e00-\u9fff\u3400-\u4dbf]')


def strip_markdown(text):
    """剔除 Markdown 语法标记，返回纯文本。"""
    # 围栏代码块
    text = re.sub(r'```.*?```', ' ', text, flags=re.DOTALL)
    text = re.sub(r'~~~.*?~~~', ' ', text, flags=re.DOTALL)
    # 行内代码
    text = re.sub(r'`[^`]*`', ' ', text)
    # 图片（去掉整体）
    text = re.sub(r'!\[[^\]]*\]\([^)]*\)', ' ', text)
    # 链接（保留文字）
    text = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', text)
    # 标题标记
    text = re.sub(r'^\s{0,3}#{1,6}\s*', '', text, flags=re.MULTILINE)
    # 加粗/斜体
    text = re.sub(r'\*\*([^*]+)\*\*', r'\1', text)
    text = re.sub(r'\*([^*]+)\*', r'\1', text)
    text = re.sub(r'__([^_]+)__', r'\1', text)
    text = re.sub(r'_([^_]+)_', r'\1', text)
    # 删除线
    text = re.sub(r'~~([^~]+)~~', r'\1', text)
    # 引用
    text = re.sub(r'^\s{0,3}>\s?', '', text, flags=re.MULTILINE)
    # 无序列表
    text = re.sub(r'^\s{0,3}[-*+]\s+', '', text, flags=re.MULTILINE)
    # 有序列表
    text = re.sub(r'^\s{0,3}\d+[.)]\s+', '', text, flags=re.MULTILINE)
    # 表格分隔行
    text = re.sub(r'^\s*\|?[\s:|-]+\|?[\s:|-]*$', '', text, flags=re.MULTILINE)
    # 表格竖线
    text = re.sub(r'\|', ' ', text)
    # 水平线
    text = re.sub(r'^\s{0,3}([-*_]\s*){3,}$', '', text, flags=re.MULTILINE)
    # 行内 HTML 标签（兜底）
    text = re.sub(r'<[^>]+>', ' ', text)
    return text


def count_cjk(text):
    return len(_CJK_RE.findall(text))


def main():
    ap = argparse.ArgumentParser(description='校验讲书逐字稿字数与时长（只校验下限，不设上限）')
    ap.add_argument('--script', required=True, help='逐字稿 Markdown 文件路径')
    ap.add_argument('--minutes', type=int, default=90, help='最低讲书时长（分钟，默认 90）')
    ap.add_argument('--wpm', type=int, default=250, help='主口径语速（字/分钟，默认 250）')
    args = ap.parse_args()

    try:
        with open(args.script, encoding='utf-8') as f:
            raw = f.read()
    except OSError as e:
        print(f'❌ 无法读取文件：{e}', file=sys.stderr)
        sys.exit(2)

    plain = strip_markdown(raw)
    cjk = count_cjk(plain)

    # 门槛字数 = 分钟 * 语速
    threshold = args.minutes * args.wpm

    # 区间折算（220–260 字/分钟）
    mins_low = round(cjk / 220, 1)
    mins_mid = round(cjk / args.wpm, 1)
    mins_high = round(cjk / 260, 1)

    print('📖 逐字稿字数校验')
    print(f'   文件：{args.script}')
    print(f'   中文字数（剔除 Markdown 后）：{cjk}')
    print(f'   折算讲书时长：{mins_high}（快 260）– {mins_mid}（中 {args.wpm}）– {mins_low}（慢 220）分钟')
    print(f'   最低要求：≥ {args.minutes} 分钟，门槛字数 ≥ {threshold} 字')
    print('   说明：只校验下限，**不设字数上限**——超出多少都合格，讲清楚优先。')

    if cjk >= threshold:
        print(f'✅ 通过：字数 {cjk} ≥ {threshold}，满足 ≥{args.minutes} 分钟讲书要求'
              f'（超出 {cjk - threshold} 字，不扣分）。')
        sys.exit(0)
    else:
        gap = threshold - cjk
        print(f'❌ 未通过：还差 {gap} 字（当前 {cjk} / 最低需要 {threshold}）。')
        print('   建议：返回大纲阶段，对配额不足的段落扩写——补充案例细节、情景演绎、')
        print('   对比论证、类比延伸、把难点概念讲白，或直接上调该段配额，然后重新校验。')
        sys.exit(1)


if __name__ == '__main__':
    main()

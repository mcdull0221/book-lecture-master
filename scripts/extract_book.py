#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
extract_book.py — 从书籍文件提取全书纯文本，自动切章并输出带 [章节标记] 的文本。

支持格式：pdf / epub / txt / docx / mobi / azw3

用法：
    python extract_book.py "<书籍文件路径>" [--max-chars 400000] [--out "<输出txt>"] [--max-chapters 120]

退出码：
    0  成功
    1  参数错误 / 文件不存在 / 解析失败
    2  mobi/azw3 无法解析，需降级（联网解读或要求用户转格式）

说明：
    - 纯文本输出为 UTF-8。
    - 按章节标题（# 标题 / 第X章 / Chapter X / 第X部分 等）切章；检测不到标题时按固定字数分块。
    - 超出 --max-chars 时在章节边界截断，保留已完整的章节。
"""

import argparse
import os
import re
import sys

# 中文字符（含中文标点）统计用
_CJK_RE = re.compile(r'[\u4e00-\u9fff\u3400-\u4dbf]')

# 章节标题检测正则（按优先级）
_HEADING_PATTERNS = [
    re.compile(r'^#{1,6}\s+(.+)'),                              # Markdown 标题
    # 第X章：后面必须是行尾/空白/标点，否则「第一章的正文…」这种段首也会被当成标题
    re.compile(r'^第\s*[0-9一二三四五六七八九十百千零两]+\s*[章卷部篇讲节](?=\s|$|[：:、，。])'),
    re.compile(r'^Chapter\s+\d+', re.IGNORECASE),               # Chapter 1
    re.compile(r'^(序言|前言|引言|导言|序|楔子|后记|附录|结语|尾声)\b'),
    re.compile(r'^(PART|Part)\s+[IVX0-9]+', re.IGNORECASE),
]


def count_cjk(text):
    return len(_CJK_RE.findall(text))


def extract_pdf(path):
    """用 pdfminer.six 提取 PDF 文本。"""
    try:
        from pdfminer.high_level import extract_text
    except ImportError:
        raise RuntimeError('缺少依赖 pdfminer.six，请先 pip install pdfminer.six')
    text = extract_text(path)
    return text


def extract_epub(path):
    """用 ebooklib + beautifulsoup4 提取 EPUB 文本。"""
    try:
        import ebooklib
        from ebooklib import epub
        from bs4 import BeautifulSoup
    except ImportError:
        raise RuntimeError('缺少依赖 ebooklib / beautifulsoup4，请先安装')
    book = epub.read_epub(path)
    parts = []
    for item in book.get_items_of_type(ebooklib.ITEM_DOCUMENT):
        try:
            soup = BeautifulSoup(item.get_content(), 'html.parser')
            # 去掉脚本与样式
            for tag in soup(['script', 'style']):
                tag.decompose()
            # 标题标签前加换行，保留章节结构
            for h in soup.find_all(['h1', 'h2', 'h3', 'h4']):
                h.insert_before('\n# ')
                h.insert_after('\n')
            txt = soup.get_text('\n')
            txt = re.sub(r'\n{3,}', '\n\n', txt)
            if txt.strip():
                parts.append(txt.strip())
        except Exception:
            continue
    if not parts:
        raise RuntimeError('EPUB 中未提取到文本内容，可能是图片型/加密 EPUB')
    return '\n\n'.join(parts)


def extract_txt(path):
    """用 chardet 检测编码后读取 TXT。"""
    try:
        import chardet
    except ImportError:
        chardet = None
    raw = open(path, 'rb').read()
    encoding = 'utf-8'
    if chardet is not None:
        detected = chardet.detect(raw)
        if detected and detected.get('encoding'):
            encoding = detected['encoding']
    try:
        return raw.decode(encoding)
    except (UnicodeDecodeError, LookupError):
        return raw.decode('utf-8', errors='replace')


def extract_docx(path):
    """用 python-docx 提取 DOCX 文本。"""
    try:
        import docx
    except ImportError:
        raise RuntimeError('缺少依赖 python-docx，请先 pip install python-docx')
    d = docx.Document(path)
    lines = []
    for para in d.paragraphs:
        style = (para.style.name or '').lower()
        text = para.text.strip()
        if not text:
            continue
        if 'heading' in style or '标题' in style:
            lines.append('# ' + text)
        else:
            lines.append(text)
    # 表格内容也一并提取
    for table in d.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            lines.append(' | '.join(cells))
    return '\n'.join(lines)


def extract_mobi(path):
    """尽力提取 mobi/azw3，失败返回 None。"""
    try:
        import mobi
    except ImportError:
        return None
    try:
        tempdir, filepath = mobi.extract(path)
        # filepath 可能是 html 或 txt
        if filepath.lower().endswith(('.html', '.htm')):
            from bs4 import BeautifulSoup
            with open(filepath, 'rb') as f:
                soup = BeautifulSoup(f.read(), 'html.parser')
            return soup.get_text('\n')
        else:
            with open(filepath, 'rb') as f:
                raw = f.read()
            return raw.decode('utf-8', errors='replace')
    except Exception:
        return None


def split_chapters(text, max_chapters=120):
    """把全文切分为 (标题, 内容) 列表。"""
    lines = text.split('\n')
    chapters = []
    current_title = '开篇'
    current_buf = []

    def is_heading(line):
        s = line.strip()
        # 真标题都很短；超过 60 字的「一行」是正文，不是标题
        if not s or len(s) > 60:
            return False
        for pat in _HEADING_PATTERNS:
            if pat.match(s):
                return True
        return False

    for line in lines:
        if is_heading(line):
            if current_buf and any(x.strip() for x in current_buf):
                chapters.append((current_title, '\n'.join(current_buf)))
            current_title = line.strip().lstrip('#').strip()[:60] or '未命名章节'
            current_buf = []
        else:
            current_buf.append(line)
    if current_buf and any(x.strip() for x in current_buf):
        chapters.append((current_title, '\n'.join(current_buf)))

    # 若没有任何章节标题命中，按固定字数分块
    if len(chapters) <= 1:
        flat = text
        block = 8000
        chapters = []
        for i in range(0, len(flat), block):
            seg = flat[i:i + block]
            if seg.strip():
                chapters.append((f'部分 {i // block + 1}', seg))

    # 限制章节数
    if len(chapters) > max_chapters:
        # 保留前 max_chapters 章，剩余的合并为"其余内容（略）"
        kept = chapters[:max_chapters]
        kept.append(('其余内容（超出章节上限，略）', ''))
        chapters = kept
    return chapters


def build_index(final_text, used, truncated, out_path, idx_path):
    """章节索引：起止行号 / 中文字数 / 开头预览。

    给「分层精读」用：先读索引选章，再 Read(文件, offset=起始行, limit=行数) 精确取片，
    不必把整本 extracted.txt 灌进上下文。纯本地计算，零模型成本。
    """
    rows = []
    pos = 0
    for title, content in used:
        marker = '[%s]' % title
        i = final_text.find(marker, pos)
        if i < 0:
            continue
        body = content.strip()
        start = final_text.count('\n', 0, i) + 1
        end = final_text.count('\n', 0, i + len(marker) + 1 + len(body)) + 1
        rows.append((title, start, end, end - start + 1, count_cjk(body),
                     body[:150].replace('\n', ' ').replace('|', '/')))
        pos = i + len(marker)

    book = os.path.splitext(os.path.basename(out_path))[0].replace('_extracted', '')
    out = ['# %s — 章节索引' % book, '',
           '> **读法**：先在表里选章，再 `Read(文件, offset=起始行, limit=行数)` 精读该章。',
           '> 全文文件：`%s`（共 %d 行 / %d 中文字）。' %
           (os.path.basename(out_path), final_text.count('\n') + 1, count_cjk(final_text)), '']
    out.append('| # | 章节 | 起—止行 | 行数 | 中文字数 | 开头预览 |')
    out.append('| --- | --- | --- | --- | --- | --- |')
    for k, (t, s, e, n, c, prev) in enumerate(rows, 1):
        out.append('| %d | %s | %d–%d | %d | %d | %s |' % (k, t.replace('|', '/'), s, e, n, c, prev))
    out.append('')
    if truncated:
        out.append('> ⚠️ 受 `--max-chars` 限制，末尾章节未写入全文，本索引只覆盖已写入部分。')
    with open(idx_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n')
    return idx_path


def main():
    ap = argparse.ArgumentParser(description='提取书籍全文并切章')
    ap.add_argument('book', help='书籍文件路径')
    ap.add_argument('--max-chars', type=int, default=400000, help='最大保留字符数（默认 400000）')
    ap.add_argument('--out', default=None, help='输出 txt 路径（默认 <书名>_extracted.txt）')
    ap.add_argument('--max-chapters', type=int, default=120, help='最大章节数（默认 120）')
    ap.add_argument('--index', nargs='?', const='__auto__', default=None,
                    help='同时输出章节索引（起止行号/字数/预览），供分层精读；不给路径则与 txt 同目录')
    args = ap.parse_args()

    path = args.book
    if not os.path.isfile(path):
        print(f'❌ 文件不存在：{path}', file=sys.stderr)
        sys.exit(1)

    ext = os.path.splitext(path)[1].lower().lstrip('.')

    handlers = {
        'pdf': extract_pdf,
        'epub': extract_epub,
        'txt': extract_txt,
        'text': extract_txt,
        'md': extract_txt,
        'markdown': extract_txt,
        'docx': extract_docx,
    }

    try:
        if ext in handlers:
            text = handlers[ext](path)
        elif ext in ('mobi', 'azw3'):
            text = extract_mobi(path)
            if text is None:
                print('⚠️ 无法解析 mobi/azw3 文件（缺少 mobi 库或解析失败）。', file=sys.stderr)
                print('建议：1) 用 Calibre 转成 epub/txt 后重试；2) 走联网降级解读。', file=sys.stderr)
                sys.exit(2)
        else:
            print(f'❌ 不支持的格式：.{ext}（支持 pdf/epub/txt/md/docx/mobi/azw3）', file=sys.stderr)
            sys.exit(1)
    except RuntimeError as e:
        print(f'❌ 解析失败：{e}', file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f'❌ 解析异常：{e}', file=sys.stderr)
        sys.exit(1)

    if not text or not text.strip():
        print('❌ 提取到的文本为空（可能是扫描版 PDF 或加密文件）。', file=sys.stderr)
        sys.exit(1)

    # 清理多余空白
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)

    # 切章
    chapters = split_chapters(text, args.max_chapters)

    # 截断到 max_chars（在章节边界）
    out_parts = []
    used = []
    total = 0
    truncated = False
    for title, content in chapters:
        chunk = f'[{title}]\n{content.strip()}\n'
        if total + len(chunk) > args.max_chars and out_parts:
            truncated = True
            break
        out_parts.append(chunk)
        used.append((title, content))
        total += len(chunk)

    final_text = '\n\n'.join(out_parts)

    # 输出
    out_path = args.out or (os.path.splitext(os.path.basename(path))[0] + '_extracted.txt')
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(final_text)

    if args.index:
        idx_path = args.index
        if idx_path == '__auto__':
            idx_path = os.path.splitext(out_path)[0] + '_index.md'
        build_index(final_text, used, truncated, out_path, idx_path)

    cjk = count_cjk(final_text)
    minutes_low = round(cjk / 260, 1)
    minutes_high = round(cjk / 220, 1)

    print('✅ 提取完成')
    print(f'   源文件：{path}')
    print(f'   输出：{out_path}')
    print(f'   章节数：{len(out_parts)}')
    print(f'   总字符数：{len(final_text)}')
    print(f'   中文字数：{cjk}')
    if args.index:
        print(f'   索引：{idx_path}（%d 章，供分层精读）' % len(used))
    print(f'   预估讲书时长：{minutes_low}–{minutes_high} 分钟（按 220–260 字/分钟）')
    if truncated:
        print(f'   ⚠️ 已按 --max-chars={args.max_chars} 在章节边界截断')


if __name__ == '__main__':
    main()

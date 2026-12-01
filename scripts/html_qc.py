#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""知识图谱 HTML 质检（html_qc）

用途
----
阶段 F 生成的单文件知识图谱必须过两道关：

1. `--lint`：静态检查——外部依赖、残留占位符、标签闭合、结构规模、体积。
2. `--shots`：用 Chrome DevTools Protocol 精确截取任意区块，并顺带检测横向溢出。

只用标准库，无需 pip 安装。截图依赖本机 Chrome / Edge / Chromium（自动探测）。

用法
----
    # 静态检查
    python scripts/html_qc.py --lint "<书名>_知识图谱.html"

    # 按区块截图（选择器逗号分隔）
    python scripts/html_qc.py --shots page.html \
        --selectors "#paradox,#pillars,#ch1,#ch2" --out ./_qc

    # 全页分段截图
    python scripts/html_qc.py --shots page.html --full --out ./_qc

    # 移动端 390 宽（同时做溢出检测）
    python scripts/html_qc.py --shots page.html --full --out ./_qc_m --width 390 --mobile

选项
----
--width      视口宽度，默认 1440
--mobile     以移动端模式渲染（配合 --width 390 使用）
--segment    单张截图最大高度，默认 1700
--keep-fixed 保留固定定位元素（进度条/侧栏导航），默认隐藏
--strict     溢出也计入失败（默认只报告）

退出码
------
0 通过 / 1 有失败项 / 2 环境问题（找不到浏览器、文件不存在等）
"""

import argparse
import base64
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from urllib.parse import urlparse

CHROME_CANDIDATES = [
    os.environ.get("CHROME_PATH", ""),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
]


# ---------------------------------------------------------------- 浏览器探测
def find_browser():
    for p in CHROME_CANDIDATES:
        if p and os.path.isfile(p):
            return p
    for name in ("google-chrome", "chromium", "chromium-browser", "msedge", "chrome"):
        p = shutil.which(name)
        if p:
            return p
    return None


def free_port(start=9300, end=9420):
    for port in range(start, end):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise RuntimeError("no free port in range")


# ---------------------------------------------------------------- 极简 WebSocket
class WS:
    def __init__(self, url, timeout=60):
        u = urlparse(url)
        self.s = socket.create_connection((u.hostname, u.port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = ("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\n"
               "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
               "Sec-WebSocket-Version: 13\r\n\r\n" % (u.path, u.hostname, u.port, key))
        self.s.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.s.recv(4096)
            if not chunk:
                raise IOError("websocket handshake failed")
            buf += chunk

    def send(self, obj):
        payload = json.dumps(obj).encode()
        header = bytearray([0x81])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        mask = os.urandom(4)
        header += mask
        self.s.sendall(bytes(header) + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def _exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.s.recv(n - len(buf))
            if not chunk:
                raise IOError("socket closed")
            buf += chunk
        return buf

    def recv(self):
        chunks = []
        while True:
            b1, b2 = self._exact(2)
            fin = b1 & 0x80
            masked = b2 & 0x80
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._exact(8))[0]
            mask = self._exact(4) if masked else None
            data = self._exact(length)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            chunks.append(data)
            if fin:
                break
        return json.loads(b"".join(chunks).decode("utf-8"))

    def call(self, mid, method, params=None):
        self.send({"id": mid, "method": method, "params": params or {}})
        while True:
            msg = self.recv()
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError("%s -> %s" % (method, msg["error"]))
                return msg.get("result", {})


def http_json(port, path):
    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


# ---------------------------------------------------------------- 静态检查
def lint(path):
    print("=" * 62)
    print("静态检查：%s" % os.path.basename(path))
    print("=" * 62)

    if not os.path.isfile(path):
        print("[FAIL] 文件不存在")
        return 1

    raw = open(path, "rb").read()
    size = len(raw)
    try:
        html = raw.decode("utf-8")
    except UnicodeDecodeError:
        print("[FAIL] 不是 UTF-8 编码")
        return 1

    fails, warns, oks = [], [], []

    # 1. 外部资源
    ext = []
    for pat, label in [
        (r'<link[^>]+href\s*=\s*["\']https?:', "外部样式 <link href=http…>"),
        (r'<script[^>]+src\s*=\s*["\']https?:', "外部脚本 <script src=http…>"),
        (r'<img[^>]+src\s*=\s*["\']https?:', "外部图片 <img src=http…>"),
        (r'@import\s+url\(\s*["\']?https?:', "@import 外部样式"),
        (r'url\(\s*["\']?https?://', "CSS url(http…) 外部资源"),
    ]:
        n = len(re.findall(pat, html, re.I))
        if n:
            ext.append("%s ×%d" % (label, n))
    if ext:
        fails.append("存在外部依赖（必须全部内联）：" + "；".join(ext))
    else:
        oks.append("零外部依赖")

    # 2. 残留占位符
    ph = []
    for pat, label in [
        (r"<!--\s*SEC\d+\s*-->", "<!--SECn-->"),
        (r"<!--\s*M\d+\s*-->", "<!--Mn-->"),
        (r"\bTODO\b", "TODO"),
        (r"\bFIXME\b", "FIXME"),
        (r"lorem ipsum", "lorem"),
        (r"\bplaceholder\b", "placeholder"),
    ]:
        n = len(re.findall(pat, html, re.I))
        if n:
            ph.append("%s ×%d" % (label, n))
    if ph:
        fails.append("残留占位符：" + "；".join(ph))
    else:
        oks.append("无残留占位符")

    # 3. 标签闭合
    for tag in ("section", "svg", "details", "style", "script", "figure", "aside"):
        a = len(re.findall(r"<%s[\s>]" % tag, html, re.I))
        b = len(re.findall(r"</%s>" % tag, html, re.I))
        if a != b:
            fails.append("<%s> 标签不配对：开 %d / 闭 %d" % (tag, a, b))
    if not any("标签不配对" in f for f in fails):
        oks.append("主要标签配对正常")

    # 4. 结构规模
    sections = re.findall(r'<section[^>]*\bid\s*=\s*"([^"]+)"', html, re.I)
    no_id = len(re.findall(r"<section(?![^>]*\bid=)", html, re.I))
    if no_id:
        warns.append("%d 个 <section> 没有 id（右侧导航无法跳转）" % no_id)
    svgs = len(re.findall(r"<svg[\s>]", html, re.I))
    if sections:
        oks.append("区块 %d 个（%s）" % (len(sections), ", ".join(sections[:8]) +
                                        ("…" if len(sections) > 8 else "")))
    structured = len(re.findall(r'class="[^"]*\b(?:flow|cmp|vchain|grid2|grid3|models|roadcards)\b', html))
    if svgs:
        oks.append("内联 SVG %d 张 / 结构化图形 %d 处" % (svgs, structured))
    elif structured:
        oks.append("无内联 SVG，结构化图形 %d 处（v4 鼓励 HTML/CSS 画图）" % structured)
    else:
        warns.append("既无内联 SVG 也无结构化图形——图谱可能退化成纯排版页")

    # 5. 自足性抽查（v3：案例要精不要多；承接/交棒保留）
    chs = len(re.findall(r'<section[^>]+class="[^"]*chapter', html))
    bridges = len(re.findall(r'class="[^"]*\bbridge\b', html))
    turns = len(re.findall(r'class="[^"]*\bturn\b', html))
    if chs:
        if bridges < chs or turns < chs:
            warns.append("承接/交棒不全：%d 个章节，bridge %d 个、turn %d 个（每章都应各有一个）"
                         % (chs, bridges, turns))
        elif bridges:
            oks.append("章节承接与交棒 %d/%d 齐备" % (bridges, chs))
    cases = len(re.findall(r'class="[^"]*\bcase\b', html))
    if cases > 6:
        warns.append("案例卡 %d 个 > 6——主线只留代表作，长案例下移讲稿/导图" % cases)

    # 6. 体量（v3：总字数是上限，不是下限）
    text = re.sub(r"<script[\s\S]*?</script>", " ", html)
    text = re.sub(r"<style[\s\S]*?</style>", " ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    cn = len(re.findall(r"[\u4e00-\u9fa5]", text))
    oks.append("中文字量 %d（主线 3800–7000 / 全页上限 15000）" % cn)
    oks.append("文件体积 %.1f KB" % (size / 1024.0))
    if size > 400 * 1024:
        warns.append("体积 %.0f KB 偏大（建议 <200KB）" % (size / 1024.0))
    if cn > 15000:
        fails.append("中文字量 %d > 15000 硬上限（细节进折叠，不要靠扩写）" % cn)
    elif cn > 12000:
        warns.append("中文字量 %d 接近 15000 上限，确认主线是否仍清晰" % cn)
    elif cn < 3800:
        warns.append("中文字量 %d < 3800——全页太薄，读者抓不到全书" % cn)

    # 6.5 v3 可读性：主线 / 段落 / 单区块 / 折叠 / 标题 / 金句 / 首屏
    # 先剔除 <details>，再剥标签——顺序反了会把折叠内容算进主线（v3 回归踩过）
    no_details = re.sub(r"<details[\s\S]*?</details>", " ", html)
    no_details = re.sub(r"<script[\s\S]*?</script>", " ", no_details)
    no_details = re.sub(r"<style[\s\S]*?</style>", " ", no_details)
    no_details = re.sub(r"<[^>]+>", " ", no_details)
    main_cn = len(re.findall(r"[\u4e00-\u9fa5]", no_details))
    if main_cn < 3800:
        warns.append("主线 %d 字 < 3800（不含折叠）——主线太薄，读者抓不到全书" % main_cn)
    elif main_cn > 7000:
        warns.append("主线 %d 字 > 7000（不含折叠）——把细节移入折叠" % main_cn)
    else:
        oks.append("主线 %d 字（3800–7000 区间）" % main_cn)

    # .cmp 列数必须与网格匹配：3 列用 .cmp，2 列必须加 .cmp--two（否则右侧空 1/3）
    lines = html.split("\n")
    cmp_bad = []
    i = 0
    while i < len(lines):
        m = re.match(r'\s*<div class="cmp([^"]*)">\s*$', lines[i])
        if m:
            cls, d, j, cols = m.group(1), 0, i, 0
            while j < len(lines):
                d += lines[j].count("<div") - lines[j].count("</div>")
                cols += lines[j].count('class="cmp__col')
                if d == 0:
                    break
                j += 1
            if cols == 2 and "cmp--two" not in cls:
                cmp_bad.append("第 %d 行（2 列未加 .cmp--two）" % (i + 1))
            elif cols not in (2, 3):
                cmp_bad.append("第 %d 行（%d 列）" % (i + 1, cols))
            i = j
        i += 1
    if cmp_bad:
        fails.append(".cmp 列数与网格不匹配：%s——2 列要加 .cmp--two，否则右侧空掉 1/3"
                     % "、".join(cmp_bad[:5]))

    paras = re.findall(r"<p[^>]*>(.*?)</p>", html, re.S)
    plens = [len(re.findall(r"[\u4e00-\u9fa5]", re.sub(r"<[^>]+>", "", p))) for p in paras]
    if plens:
        longest = max(plens)
        if longest > 250:
            fails.append("最长段落 %d 字 > 250——拆段" % longest)
        over150 = len([x for x in plens if x > 150])
        if over150 >= 8:
            warns.append("%d 个段落 > 150 字（建议 ≤120 字/段）" % over150)

    for sid, body in re.findall(r"<section[^>]*\bid\s*=\"([^\"]+)\"[^>]*>([\s\S]*?)</section>", html, re.I):
        bt = re.sub(r"<script[\s\S]*?</script>", " ", body)
        bt = re.sub(r"<style[\s\S]*?</style>", " ", bt)
        bt = re.sub(r"<[^>]+>", " ", bt)
        bc = len(re.findall(r"[\u4e00-\u9fa5]", bt))
        if bc > 1200:
            warns.append("区块 %s 有 %d 字 > 1200" % (sid, bc))

    quotes = re.findall(r'<div class="q[^"]*"><p>(.*?)</p>', html, re.S)
    if len(quotes) > 8:
        warns.append("金句 %d 条 > 8——只留最代表作的" % len(quotes))
    qd = [q for q in set(quotes) if quotes.count(q) > 1]
    if qd:
        fails.append("金句完全重复 %d 条" % len(qd))

    glosses = re.findall(r'<button[^>]+class="[^"]*gloss[^"]*"[^>]*>(.*?)</button>', html, re.S)
    labels = {}
    for g in glosses:
        lbl = re.sub(r"<[^>]+>", "", g).strip()
        labels[lbl] = labels.get(lbl, 0) + 1
    rep = [k for k, v in labels.items() if v >= 3]
    if rep:
        warns.append("概念被多次加注（≥3）：%s——定义只应在首次出现" % "、".join(rep[:3]))

    h2n = len(re.findall(r"<h2[\s>]", html, re.I))
    if h2n == 0:
        warns.append("没有 h2——核心思想应用 h2 分级")
    elif h2n < 3:
        warns.append("h2 只有 %d 个，核心思想建议 3–5 个 h2" % h2n)

    body_at = html.find("<body")
    if body_at < 0:
        body_at = 0
    mclaim = re.search(r'class="[^"]*\bclaim\b', html)
    if mclaim:
        prefix = html[body_at:mclaim.start()]
        prefix = re.sub(r"<details[\s\S]*?</details>", " ", prefix)
        prefix = re.sub(r"<svg[\s\S]*?</svg>", " ", prefix)
        prefix = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", prefix)
        prefix = re.sub(r"<[^>]+>", " ", prefix)
        pre_cn = len(re.findall(r"[\u4e00-\u9fa5]", prefix))
        if pre_cn > 1200:
            warns.append("首个主张之前已有 %d 字正文 > 1200——首屏应直给结论" % pre_cn)

    ds = re.findall(r"<details[\s\S]*?</details>", html)
    d_cn = sum(len(re.findall(r"[\u4e00-\u9fa5]", re.sub(r"<[^>]+>", " ", d))) for d in ds)
    if len(ds) < 3 or d_cn < 1200:
        warns.append("折叠内容偏少（details %d 个 / %d 字）——可能出现「假折叠」" % (len(ds), d_cn))

    # 7. 必要 meta
    if not re.search(r'<meta[^>]+name\s*=\s*["\']viewport', html, re.I):
        fails.append("缺少 viewport meta（移动端会缩小显示）")
    if not re.search(r'<html[^>]+lang\s*=\s*["\']zh', html, re.I):
        warns.append("<html> 未声明 lang=\"zh-CN\"")
    if not re.search(r"prefers-reduced-motion", html):
        warns.append("未处理 prefers-reduced-motion（无障碍）")
    if not re.search(r"@media[^{]*max-width", html):
        warns.append("没有任何响应式断点")

    # 8. 外链锚点
    external_links = re.findall(r'<a[^>]+href\s*=\s*["\'](https?://[^"\']+)', html, re.I)
    if external_links:
        warns.append("正文含 %d 个外部链接（确认无误即可）" % len(external_links))

    for o in oks:
        print("  [ OK ] " + o)
    for w in warns:
        print("  [WARN] " + w)
    for f in fails:
        print("  [FAIL] " + f)

    print("-" * 62)
    if fails:
        print("结果：未通过（%d 项失败 / %d 项提醒）" % (len(fails), len(warns)))
        return 1
    print("结果：通过（%d 项提醒）" % len(warns))
    return 0


# ---------------------------------------------------------------- 截图
INJECT_FORCE_VISIBLE = """
(function(){
  document.querySelectorAll('.rv,.rv-l,.rv-s,.reveal,[data-reveal]').forEach(function(e){e.classList.add('in');});
  document.querySelectorAll('.cal').forEach(function(e){e.classList.add('in');});
  document.querySelectorAll('.draw-path,[data-draw]').forEach(function(e){e.style.strokeDashoffset=0;});
  document.querySelectorAll('[data-count]').forEach(function(e){e.textContent=e.getAttribute('data-count');});
  document.querySelectorAll('details').forEach(function(e){/* 保持默认折叠 */});
  void 0;
})()
"""


def measure_overflow(ws):
    js = """(function(){
      document.documentElement.style.overflow='visible';
      document.body.style.overflow='visible';
      var w = document.documentElement.clientWidth;
      function inScroller(e){
        var p = e.parentElement;
        while (p && p !== document.documentElement) {
          var s = getComputedStyle(p);
          if ((s.overflowX === 'auto' || s.overflowX === 'scroll') && p.scrollWidth > p.clientWidth + 1) return true;
          p = p.parentElement;
        }
        return false;
      }
      var out = [];
      Array.prototype.forEach.call(document.querySelectorAll('body *'), function(e){
        if (inScroller(e)) return;
        var r = e.getBoundingClientRect();
        if (r.right > w + 1 || r.width > w + 1) {
          var cls = (typeof e.className === 'string') ? e.className.slice(0, 34) : '';
          out.push(e.tagName.toLowerCase() + (cls ? '.' + cls.replace(/\\s+/g, '.') : '') +
                   '  w=' + Math.round(r.width) + ' right=' + Math.round(r.right));
        }
      });
      return {w: w, sw: document.documentElement.scrollWidth,
              bw: document.body.scrollWidth, items: out.slice(0, 20), total: out.length};
    })()"""
    r = ws.call(900, "Runtime.evaluate", {"expression": js, "returnByValue": True})
    return r["result"]["value"]


def shots(path, selectors, full, outdir, width, height, mobile, segment, keep_fixed,
          expand=False, strict=False):
    browser = find_browser()
    if not browser:
        print("[FAIL] 找不到 Chrome / Edge / Chromium。请安装，或设置环境变量 CHROME_PATH 指向浏览器可执行文件。")
        return 2

    os.makedirs(outdir, exist_ok=True)
    port = free_port()
    profile = tempfile.mkdtemp(prefix="kg_qc_profile_")
    url = "file:///" + os.path.abspath(path).replace("\\", "/").replace(" ", "%20")

    proc = subprocess.Popen(
        [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
         "--force-device-scale-factor=1",
         "--window-size=%d,%d" % (width, height),
         "--remote-debugging-port=%d" % port,
         "--user-data-dir=" + profile,
         "--no-first-run", "--no-default-browser-check", "--allow-file-access-from-files",
         "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    saved = []
    try:
        targets = None
        for _ in range(80):
            try:
                targets = http_json(port, "/json/list")
                if targets:
                    break
            except Exception:
                time.sleep(0.25)
        if not targets:
            print("[FAIL] 浏览器启动超时")
            return 2

        page = [t for t in targets if t.get("type") == "page"][0]
        ws = WS(page["webSocketDebuggerUrl"])
        ws.call(1, "Page.enable")
        ws.call(2, "Runtime.enable")
        ws.call(3, "Emulation.setDeviceMetricsOverride",
               {"width": width, "height": height, "deviceScaleFactor": 1,
                "mobile": bool(mobile), "screenWidth": width, "screenHeight": height,
                "positionX": 0, "positionY": 0, "dontSetVisibleSize": False})
        ws.call(4, "Page.navigate", {"url": url})

        for _ in range(100):
            r = ws.call(100, "Runtime.evaluate",
                        {"expression": "document.readyState", "returnByValue": True})
            if r.get("result", {}).get("value") == "complete":
                break
            time.sleep(0.2)
        time.sleep(1.6)

        ws.call(200, "Runtime.evaluate", {"expression": INJECT_FORCE_VISIBLE})
        if expand:
            ws.call(202, "Runtime.evaluate", {"expression":
                "document.querySelectorAll('details').forEach(function(e){e.open=true});"
                "void 0"})
        if not keep_fixed:
            ws.call(201, "Runtime.evaluate", {"expression":
                "document.querySelectorAll('.rail,.progress').forEach(function(e){e.style.display='none'});"
                "void 0"})
        time.sleep(0.9)

        of = measure_overflow(ws)
        print("=" * 62)
        print("截图：%d px 视口 | 页面逻辑宽 %s | scrollWidth %s" % (of["w"], of["w"], of["sw"]))
        print("=" * 62)
        if of["items"]:
            print("[WARN] 检测到 %d 个元素超出视口宽度（前 %d 个）：" % (of["total"], len(of["items"])))
            for it in of["items"]:
                print("       - " + it)
        else:
            print("[ OK ] 无横向溢出")

        total_h = ws.call(202, "Runtime.evaluate",
                          {"expression": "document.body.scrollHeight", "returnByValue": True})["result"]["value"]
        print("[INFO] 页面总高 %d px" % total_h)

        jobs = []
        if full:
            y = 0
            while y < total_h:
                h = min(segment, total_h - y)
                jobs.append(("full_%03d" % (len(jobs) + 1), 0, y, width, h))
                y += h
        for sel in selectors:
            expr = ("(function(){var e=document.querySelector(%s);if(!e)return '0,0,0,0';"
                    "var r=e.getBoundingClientRect();"
                    "return [r.left,r.top+window.pageYOffset,r.width,r.height].join(',');})()"
                    % json.dumps(sel))
            v = ws.call(203, "Runtime.evaluate",
                        {"expression": expr, "returnByValue": True})["result"]["value"]
            if not v:
                print("[WARN] 选择器无匹配：%s" % sel)
                continue
            x, y, w, h = [float(t) for t in v.split(",")]
            if w <= 0 or h <= 0:
                print("[WARN] 元素尺寸为 0：%s" % sel)
                continue
            name = re.sub(r"[^0-9A-Za-z_\u4e00-\u9fa5-]+", "", sel.replace("#", "").replace(".", "_")) or "block"
            y = max(0.0, y)
            idx = 0
            left = h
            while left > 0:
                hh = min(segment, left)
                jobs.append((name + ("" if idx == 0 else "_%d" % idx), max(0.0, x), y,
                             min(w, width - max(0.0, x)), hh))
                y += hh
                left -= hh
                idx += 1

        for i, (name, x, y, w, h) in enumerate(jobs):
            res = ws.call(300 + i, "Page.captureScreenshot", {
                "format": "png", "captureBeyondViewport": True, "fromSurface": True,
                "clip": {"x": x, "y": y, "width": w, "height": h, "scale": 1}})
            fp = os.path.join(outdir, "%s.png" % name)
            with open(fp, "wb") as f:
                f.write(base64.b64decode(res["data"]))
            saved.append(fp)
            print("  [SHOT] %-24s %4.0f x %4.0f -> %s" % (name, w, h, fp))

        # 溢出清单非空时：strict 下判失败（退出码 1），否则只报告
        return 1 if (strict and of["items"]) else 0

    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)


TRIAGE_JS = r"""(function(){
  var W = document.documentElement.clientWidth;
  function cls(e){var c=(typeof e.className==='string')?e.className:'';
    return e.tagName.toLowerCase()+(c?'.'+c.trim().replace(/\s+/g,'.'):'');}
  function inScroller(e){
    var p=e.parentElement;
    while(p&&p!==document.documentElement){
      var s=getComputedStyle(p);
      if((s.overflowX==='auto'||s.overflowX==='scroll')&&p.scrollWidth>p.clientWidth+1){return true;}
      p=p.parentElement;
    }
    return false;
  }
  var ov=[];
  Array.prototype.forEach.call(document.querySelectorAll('body *'),function(e){
    if(inScroller(e)){return;}
    var r=e.getBoundingClientRect();
    if(r.right>W+1||r.width>W+1){ov.push(cls(e)+' w='+Math.round(r.width));}
  });
  var secs=[];
  Array.prototype.forEach.call(
    document.querySelectorAll('section[id],header[id],footer'),
    function(s){
      var t=(s.innerText||'');
      var cn=(t.match(/[\u4e00-\u9fa5]/g)||[]).length;
      secs.push([s.id||s.tagName.toLowerCase(),cn]);
    });
  var figs=[];
  Array.prototype.forEach.call(document.querySelectorAll('figure.fig'),function(f,i){
    var svg=f.querySelector('svg');
    if(!svg){figs.push([i+1,'html',0,0,0]);return;}
    var ts=svg.querySelectorAll('text');var chars=0;var minH=999;
    Array.prototype.forEach.call(ts,function(t){
      chars+=(t.textContent||'').replace(/\s+/g,'').length;
      var h=t.getBoundingClientRect().height;
      if(h>0&&h<minH){minH=h;}
    });
    figs.push([i+1,'svg',ts.length,chars,(minH===999?0:Math.round(minH*10)/10)]);
  });
  return {
    w:W, total:ov.length, ov:ov.slice(0,12),
    secs:secs, figs:figs, height:document.documentElement.scrollHeight,
    counts:{
      sec:document.querySelectorAll('section[id]').length,
      fig:document.querySelectorAll('figure.fig').length,
      svg:document.querySelectorAll('svg').length,
      case:document.querySelectorAll('.case').length,
      cl:document.querySelectorAll('.cl').length,
      claim:document.querySelectorAll('.claim').length,
      bridge:document.querySelectorAll('.bridge').length,
      turn:document.querySelectorAll('.turn').length
    }
  };
})()"""


def triage(path, report=None):
    """纯文本体检：溢出 / 区块字数 / 图表文字量。不出图，不产生视觉 token。"""
    browser = find_browser()
    if not browser:
        print("[FAIL] 找不到 Chrome / Edge / Chromium。请安装，或设置环境变量 CHROME_PATH 指向浏览器可执行文件。")
        return 2

    port = free_port()
    profile = tempfile.mkdtemp(prefix="kg_triage_profile_")
    url = "file:///" + os.path.abspath(path).replace("\\", "/").replace(" ", "%20")
    proc = subprocess.Popen(
        [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
         "--force-device-scale-factor=1", "--window-size=1440,1000",
         "--remote-debugging-port=%d" % port,
         "--user-data-dir=" + profile,
         "--no-first-run", "--no-default-browser-check", "--allow-file-access-from-files",
         "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    out = []
    def emit(s=""):
        out.append(s)

    try:
        targets = None
        for _ in range(80):
            try:
                targets = http_json(port, "/json/list")
                if targets:
                    break
            except Exception:
                time.sleep(0.25)
        if not targets:
            print("[FAIL] 浏览器启动超时")
            return 2

        page = [t for t in targets if t.get("type") == "page"][0]
        ws = WS(page["webSocketDebuggerUrl"])
        ws.call(1, "Page.enable")
        ws.call(2, "Runtime.enable")

        results = {}
        for w, h, mob in ((1440, 1000, False), (390, 844, True)):
            ws.call(3, "Emulation.setDeviceMetricsOverride",
                   {"width": w, "height": h, "deviceScaleFactor": 1,
                    "mobile": bool(mob), "screenWidth": w, "screenHeight": h,
                    "positionX": 0, "positionY": 0, "dontSetVisibleSize": False})
            ws.call(4, "Page.navigate", {"url": url})
            for _ in range(100):
                r = ws.call(100, "Runtime.evaluate",
                            {"expression": "document.readyState", "returnByValue": True})
                if r.get("result", {}).get("value") == "complete":
                    break
                time.sleep(0.2)
            time.sleep(1.4)
            ws.call(200, "Runtime.evaluate", {"expression": INJECT_FORCE_VISIBLE})
            time.sleep(0.6)
            r = ws.call(300, "Runtime.evaluate",
                        {"expression": TRIAGE_JS, "returnByValue": True})
            results[w] = r["result"]["value"]

        d = results[1440]
        m = results[390]

        emit("=" * 62)
        emit("文本体检：%s" % os.path.basename(path))
        emit("=" * 62)
        emit("页面总高 桌面 %d px / 移动 %d px" % (d["height"], m["height"]))
        for label, r in (("1440", d), ("390 ", m)):
            if r["total"]:
                emit("[WARN] %s 宽度下 %d 个元素横向溢出：" % (label, r["total"]))
                for it in r["ov"]:
                    emit("        - " + it)
            else:
                emit("[ OK ] %s 宽度无横向溢出" % label)

        emit("")
        emit("区块字数（中文字符，用于核对配额）")
        total = 0
        line = []
        for sid, cn in d["secs"]:
            total += cn
            line.append("%s=%d" % (sid, cn))
            if len("  ".join(line)) > 86:
                emit("  " + "  ".join(line))
                line = []
        if line:
            emit("  " + "  ".join(line))
        emit("  合计 %d（lint 口径的正文中文字量一般略低于此值）" % total)

        emit("")
        emit("图表体检（用 390 宽度实测；文字型 → 改 HTML，渲染高 <9px → 手机读不了）")
        bad = 0
        for idx, kind, ntext, chars, minh in m["figs"]:
            if kind == "html":
                emit("  fig%-2d  HTML 排版                OK" % idx)
                continue
            verdict = []
            if chars > 160 or ntext > 10:
                verdict.append("文字型，建议改 HTML")
            if minh and minh < 9.0:
                verdict.append("渲染高 %.1fpx 过小" % minh)
            if verdict:
                bad += 1
            emit("  fig%-2d  svg  text=%d 个/%d 字  390下最小渲染高 %.1fpx  %s"
                 % (idx, ntext, chars, minh, "；".join(verdict) if verdict else "OK"))
        emit("")

        c = d["counts"]
        emit("计数  section %d / figure %d / svg %d / .case %d / .cl %d"
             % (c["sec"], c["fig"], c["svg"], c["case"], c["cl"]))
        emit("结构  claim %d / bridge %d / turn %d（bridge 应等于 turn，且等于 chapter 数）"
             % (c["claim"], c["bridge"], c["turn"]))
        emit("")
        if bad:
            emit("结论：%d 张图表需要处理；建议只对这几张跑 --selectors 截图后逐张看。" % bad)
        else:
            emit("结论：无溢出、无文字型图表。仍需至少看首屏 + 2 个代表章节（每类图一张）。")
        if d["total"] or m["total"]:
            emit("      溢出项优先修，修完再复跑一次 --triage（比截图快，且不耗视觉 token）。")
    finally:
        try:
            proc.kill()
        except Exception:
            pass
        shutil.rmtree(profile, ignore_errors=True)

    text = "\n".join(out)
    print(text)
    if report:
        with open(report, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print("\n报告已写入：%s" % report)
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="知识图谱 HTML 质检：静态检查 + 按区块截图。",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("html", help="待检查的 HTML 文件")
    ap.add_argument("--lint", action="store_true", help="静态检查")
    ap.add_argument("--triage", action="store_true", help="纯文本体检（溢出/区块字数/图表文字量），不出图")
    ap.add_argument("--report", default="", help="配合 --triage，把文本报告另存为文件")
    ap.add_argument("--shots", action="store_true", help="截图")
    ap.add_argument("--selectors", default="", help="逗号分隔的 CSS 选择器，如 #ch1,#ch2")
    ap.add_argument("--full", action="store_true", help="全页分段截图")
    ap.add_argument("--out", default="./_qc", help="截图输出目录（默认 ./_qc）")
    ap.add_argument("--width", type=int, default=1440, help="视口宽度，默认 1440")
    ap.add_argument("--height", type=int, default=1000, help="视口高度，默认 1000")
    ap.add_argument("--mobile", action="store_true", help="移动端模式（配合 --width 390）")
    ap.add_argument("--segment", type=int, default=1700, help="单张截图最大高度，默认 1700")
    ap.add_argument("--keep-fixed", action="store_true", help="保留进度条/导航等固定元素")
    ap.add_argument("--expand", action="store_true", help="截图前展开所有 <details>（避免折叠漏检）")
    ap.add_argument("--strict", action="store_true", help="溢出也计入失败")
    args = ap.parse_args()

    if not args.lint and not args.shots and not args.triage:
        args.lint = True

    code = 0
    if args.lint:
        code |= lint(args.html)
    if args.triage:
        rc = triage(args.html, args.report)
        if rc:
            code = rc
    if args.shots:
        sels = [s.strip() for s in args.selectors.split(",") if s.strip()]
        rc = shots(args.html, sels, args.full, args.out, args.width, args.height,
                   args.mobile, args.segment, args.keep_fixed, args.expand, args.strict)
        if rc:
            code = rc
    return code


if __name__ == "__main__":
    sys.exit(main())

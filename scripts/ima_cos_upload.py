#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ima 知识库文件入库 · 第 2 步：把文件上传到腾讯云 COS

背景
----
ima 知识库入库是三步协议（见 references/ima-upload.md）：

    1. create_media（MCP 工具）  → 拿到 media_id + 一整套 COS 临时凭证
    2. 上传文件到 COS（本脚本）  → 文件真正落到对象存储
    3. add_knowledge（MCP 工具） → 挂载到知识库并触发解析

本脚本只负责第 2 步。第 1、3 步必须由智能体调用 ima 连接器工具完成，
**任何一步缺失都不算入库成功**。

用法
----
    # 检查任务文件是否完整（不发请求、不上传）
    python scripts/ima_cos_upload.py --jobs ima_jobs.json --check-only

    # 本地演练：生成签名并打印请求头（token 打码），不发网络请求
    python scripts/ima_cos_upload.py --jobs ima_jobs.json --dry-run

    # 正式上传（失败自动重试一次网络类错误）
    python scripts/ima_cos_upload.py --jobs ima_jobs.json --report ima_report.json

任务文件（jobs.json）格式
------------------------
    [
      {
        "file_name": "《原子习惯》_讲书逐字稿.md",
        "local_path": "D:/work/原子习惯_讲书逐字稿.md",
        "media_id": "markdown_cls1_xxx",
        "file_size": 152340,
        "content_type": "text/markdown",
        "cred": {
          "token": "...", "secret_id": "...", "secret_key": "...",
          "start_time": "1793348389", "expired_time": "1793391589",
          "bucket_name": "ima-share-kb-1258344701", "region": "ap-shanghai",
          "cos_key": "5/xxxx/file_manager/xxxx.md"
        }
      }
    ]

    - `file_size` / `content_type` 可省略：file_size 省略则不校验大小；
      content_type 省略按扩展名推断（.md/.markdown → text/markdown）。
    - `cred` 的字段名必须与 create_media 返回值一致，脚本会按需读取。

create_media 现在有**两种返回形态**，脚本都支持，任务文件二选一即可：

    A. 预签名直传（新，upload_mode=1）——推荐
       { ..., "presigned_url": "https://...", "auth_headers": {"Authorization": "..."} }

    B. COS 临时凭证（旧，upload_mode=0）
       { ..., "cred": { "token": "...", "secret_id": "...", ... } }

    带 presigned_url 时走 A（原样携带 auth_headers 发 PUT，不自行签名）；
    否则走 B（内置 COS 签名 v5）。

退出码
------
    0  全部上传成功
    1  有文件失败（详见报告）
    2  任务文件本身有问题（缺字段 / 文件不存在 / 大小不符）
"""

import argparse
import hashlib
import hmac
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# ---------------------------------------------------------------- 常量

CONTENT_TYPE_BY_EXT = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".txt": "text/plain",
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".html": "text/html",
    ".epub": "application/epub+zip",
    ".xmind": "application/x-xmind",
}

REQUIRED_CRED_FIELDS = (
    "token",
    "secret_id",
    "secret_key",
    "start_time",
    "expired_time",
    "bucket_name",
    "region",
    "cos_key",
)

# 这些错误重试无意义，必须回到第 1 步重建 media
FATAL_COS_CODES = {
    "InvalidAccessKeyId",   # 凭证已作废/不被识别 → 重新 create_media
    "SignatureDoesNotMatch",  # 签名不匹配 → 通常也是凭证或时间窗问题
    "RequestTimeTooSkewed",
    "AccessDenied",
    "NoSuchBucket",
}


# ---------------------------------------------------------------- 工具函数

def setup_stdout():
    """Windows 控制台默认非 UTF-8，统一成 UTF-8 避免中文输出报错。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


def guess_content_type(path, override=None):
    if override:
        return override
    ext = Path(path).suffix.lower()
    if ext in CONTENT_TYPE_BY_EXT:
        return CONTENT_TYPE_BY_EXT[ext]
    guessed, _ = mimetypes.guess_type(path)
    return guessed or "application/octet-stream"


def hmac_sha1(key, msg):
    return hmac.new(key.encode("utf-8"), msg.encode("utf-8"), hashlib.sha1).hexdigest()


def parse_cos_error(body):
    """从 COS 的 XML 错误体里取出 Code，便于分类处置。"""
    if not body:
        return ""
    import re
    m = re.search(r"<Code>([^<]+)</Code>", body)
    return m.group(1) if m else ""


# ---------------------------------------------------------------- 预签名直传

def presigned_url_of(job):
    """兼容 create_media 的几种返回写法，取出 PUT 地址。"""
    if job.get("presigned_url"):
        return job["presigned_url"]
    u = job.get("upload_url")
    if isinstance(u, dict):
        return u.get("presigned_url") or u.get("url") or ""
    if isinstance(u, str):
        return u
    return ""


def is_presigned(job):
    return bool(presigned_url_of(job))


def build_presigned_spec(job):
    """预签名模式：URL 自带签名，只需原样带上 auth_headers。"""
    headers = job.get("auth_headers") or {}
    if isinstance(headers, list):  # 兼容 [{"name":..,"value":..}] 形态
        headers = {h.get("name"): h.get("value") for h in headers if h.get("name")}
    # Content-Length 必须由 urllib 按实际 body 长度写入，手写会冲突
    headers = {k: v for k, v in headers.items() if k.lower() != "content-length"}
    return {
        "url": presigned_url_of(job),
        "headers": headers,
        "content_type": guess_content_type(job["local_path"], job.get("content_type")),
    }


def mask_url(url):
    """演练时把 query 里的签名参数打码，避免整串凭证进日志。"""
    parts = urllib.parse.urlsplit(url)
    pairs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    masked = [(k, (v[:10] + "...") if len(v) > 24 else v) for k, v in pairs]
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, parts.path,
         urllib.parse.urlencode(masked), parts.fragment))


def upload_presigned(job):
    spec = build_presigned_spec(job)
    with open(job["local_path"], "rb") as f:
        body = f.read()
    req = urllib.request.Request(spec["url"], data=body, method="PUT")
    has_ct = False
    for name, value in spec["headers"].items():
        req.add_header(name, value)
        if name.lower() == "content-type":
            has_ct = True
    if not has_ct:
        req.add_header("Content-Type", spec["content_type"])
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return True, resp.status, "", "presigned:ok"
    except urllib.error.HTTPError as exc:
        raw = exc.read()[:800].decode("utf-8", "replace")
        code = parse_cos_error(raw) or ("HTTP%d" % exc.code)
        return False, exc.code, code, "presigned:" + raw[:300]
    except Exception as exc:
        return False, -1, "", "presigned:" + str(exc)[:300]


# ---------------------------------------------------------------- 签名与上传

def build_signed_headers(job):
    """按 COS 签名 v5（q-sign-algorithm=sha1）生成请求头。"""
    cred = job["cred"]
    content_type = guess_content_type(job["local_path"], job.get("content_type"))

    host = "%s.cos.%s.myqcloud.com" % (cred["bucket_name"], cred["region"])
    key_path = "/" + cred["cos_key"].lstrip("/")
    uri = urllib.parse.quote(key_path, safe="/-_.~")
    keytime = "%s;%s" % (cred["start_time"], cred["expired_time"])

    sign_key = hmac_sha1(cred["secret_key"], keytime)
    header_list = "content-type;host"
    http_headers = "content-type=%s&host=%s" % (
        urllib.parse.quote(content_type, safe=""),
        urllib.parse.quote(host, safe=""),
    )
    http_string = "put\n%s\n\n%s\n" % (uri, http_headers)
    string_to_sign = "sha1\n%s\n%s\n" % (
        keytime,
        hashlib.sha1(http_string.encode("utf-8")).hexdigest(),
    )
    signature = hmac_sha1(sign_key, string_to_sign)

    authorization = (
        "q-sign-algorithm=sha1&q-ak=%s&q-sign-time=%s&q-key-time=%s"
        "&q-header-list=%s&q-url-param-list=&q-signature=%s"
    ) % (cred["secret_id"], keytime, keytime, header_list, signature)

    return {
        "url": "https://%s%s" % (host, uri),
        "host": host,
        "content_type": content_type,
        "headers": {
            "Content-Type": content_type,
            "Host": host,
            "x-cos-security-token": cred["token"],
            "Authorization": authorization,
        },
    }


def upload_once(job):
    """执行一次 PUT，返回 (ok, http_status, error_code, message)。"""
    if is_presigned(job):
        return upload_presigned(job)
    spec = build_signed_headers(job)
    with open(job["local_path"], "rb") as f:
        body = f.read()

    # 有官方 SDK 就走 SDK（签名细节由它保证），否则用内置签名
    try:
        from qcloud_cos import CosConfig, CosS3Client  # type: ignore
    except ImportError:
        CosConfig = None

    if CosConfig is not None:
        cred = job["cred"]
        try:
            cfg = CosConfig(
                Region=cred["region"],
                SecretId=cred["secret_id"],
                SecretKey=cred["secret_key"],
                Token=cred["token"],
                Scheme="https",
            )
            client = CosS3Client(cfg)
            client.put_object(
                Bucket=cred["bucket_name"],
                Body=body,
                Key=cred["cos_key"],
                ContentType=spec["content_type"],
            )
            return True, 200, "", "sdk:ok"
        except Exception as exc:  # SDK 抛的是业务异常，取出 code
            code = ""
            text = str(exc)
            if "code" in text:
                import re
                m = re.search(r"'code':\s*'([^']+)'", text)
                if m:
                    code = m.group(1)
            return False, 0, code, "sdk:" + text[:300]

    req = urllib.request.Request(spec["url"], data=body, method="PUT")
    for name, value in spec["headers"].items():
        req.add_header(name, value)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return True, resp.status, "", "stdlib:ok"
    except urllib.error.HTTPError as exc:
        raw = exc.read()[:800].decode("utf-8", "replace")
        return False, exc.code, parse_cos_error(raw), "stdlib:" + raw[:300]
    except Exception as exc:
        return False, -1, "", "stdlib:" + str(exc)[:300]


def upload_with_retry(job, retries):
    attempt = 0
    last = None
    while attempt <= retries:
        ok, status, code, msg = upload_once(job)
        if ok:
            return True, status, code, msg, attempt + 1
        last = (ok, status, code, msg)
        # 凭证类错误重试无意义，直接返回让上层提示重建 media
        if code in FATAL_COS_CODES:
            return last[0], last[1], last[2], last[3], attempt + 1
        attempt += 1
        if attempt <= retries:
            time.sleep(min(2 * attempt, 5))
    return last[0], last[1], last[2], last[3], attempt + 1


# ---------------------------------------------------------------- 任务校验

def validate_jobs(jobs):
    """返回 (可用任务列表, 问题列表)。"""
    ok_jobs, problems = [], []
    for idx, job in enumerate(jobs):
        name = job.get("file_name") or "第%d项" % (idx + 1)
        missing = [k for k in ("local_path", "media_id") if not job.get(k)]
        if missing:
            problems.append("%s：缺少字段 %s" % (name, ", ".join(missing)))
            continue
        if not is_presigned(job):
            if not job.get("cred"):
                problems.append(
                    "%s：既没有 presigned_url 也没有 cred——"
                    "请把 create_media 的返回原样写进任务文件" % name)
                continue
            cred = job["cred"]
            miss_cred = [k for k in REQUIRED_CRED_FIELDS if not cred.get(k)]
            if miss_cred:
                problems.append("%s：cred 缺少字段 %s" % (name, ", ".join(miss_cred)))
                continue
        path = Path(job["local_path"])
        if not path.is_file():
            problems.append("%s：本地文件不存在 %s" % (name, path))
            continue
        real_size = path.stat().st_size
        if real_size <= 0:
            problems.append("%s：本地文件为空" % name)
            continue
        expect = job.get("file_size")
        if expect and int(expect) != real_size:
            problems.append(
                "%s：file_size 与实际不符（create_media=%s，实际=%s）——"
                "请以实际大小重新 create_media" % (name, expect, real_size)
            )
            continue
        job["_real_size"] = real_size
        ok_jobs.append(job)
    return ok_jobs, problems


# ---------------------------------------------------------------- 主流程

def main():
    setup_stdout()
    parser = argparse.ArgumentParser(
        description="ima 知识库入库第 2 步：上传文件到 COS（create_media → 本脚本 → add_knowledge）"
    )
    parser.add_argument("--jobs", required=True, help="任务 JSON 路径")
    parser.add_argument("--report", default="", help="上传报告 JSON 输出路径（可选）")
    parser.add_argument("--retries", type=int, default=1, help="网络类错误重试次数，默认 1")
    parser.add_argument("--check-only", action="store_true", help="只校验任务文件，不上传")
    parser.add_argument("--dry-run", action="store_true", help="生成签名并打印请求头，不发请求")
    args = parser.parse_args()

    jobs_path = Path(args.jobs)
    if not jobs_path.is_file():
        print("[FATAL] 任务文件不存在：%s" % jobs_path)
        return 2
    try:
        jobs = json.loads(jobs_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print("[FATAL] 任务文件不是合法 JSON：%s" % exc)
        return 2
    if isinstance(jobs, dict):
        jobs = [jobs]
    if not isinstance(jobs, list) or not jobs:
        print("[FATAL] 任务文件应为非空数组")
        return 2

    ok_jobs, problems = validate_jobs(jobs)
    for msg in problems:
        print("[问题] " + msg)
    if args.check_only or args.dry_run:
        print("校验完成：可用 %d 项，问题 %d 项" % (len(ok_jobs), len(problems)))
        if args.dry_run:
            for job in ok_jobs:
                if is_presigned(job):
                    spec = build_presigned_spec(job)
                    print("\n--- %s (%d 字节) ---" % (job["file_name"], job["_real_size"]))
                    print("PUT %s" % mask_url(spec["url"]))
                    print("Content-Type: %s" % spec["content_type"])
                    for k, v in spec["headers"].items():
                        print("%s: %s" % (k, (v[:16] + "...") if len(v) > 24 else v))
                    continue
                spec = build_signed_headers(job)
                masked = spec["headers"]["x-cos-security-token"]
                masked = masked[:12] + "..." + masked[-6:] if len(masked) > 24 else "***"
                print("\n--- %s (%d 字节) ---" % (job["file_name"], job["_real_size"]))
                print("PUT %s" % spec["url"])
                print("Content-Type: %s" % spec["content_type"])
                print("x-cos-security-token: %s" % masked)
                print("Authorization: %s" % spec["headers"]["Authorization"][:120] + "...")
        return 0 if not problems else 2

    if problems:
        print("[FATAL] 存在 %d 项任务问题，已中止，避免无效上传" % len(problems))
        return 2

    results = []
    for job in ok_jobs:
        ok, status, code, msg, attempts = upload_with_retry(job, args.retries)
        results.append(
            {
                "file_name": job.get("file_name"),
                "media_id": job["media_id"],
                "local_path": job["local_path"],
                "bytes": job["_real_size"],
                "ok": ok,
                "http_status": status,
                "cos_code": code,
                "message": msg,
                "attempts": attempts,
                "need_new_media": code in FATAL_COS_CODES,
            }
        )
        flag = "OK  " if ok else "FAIL"
        extra = ""
        if not ok:
            extra = " [%s] %s" % (code or status, msg[:160])
            if code == "InvalidAccessKeyId":
                extra += " → 该套凭证已作废，请重新 create_media 后重试本文件"
        print("%s %s (%d 字节)%s" % (flag, job.get("file_name"), job["_real_size"], extra))

    total = len(results)
    passed = sum(1 for r in results if r["ok"])
    print("\n完成：%d/%d 上传成功" % (passed, total))
    failed = [r for r in results if not r["ok"]]
    if failed:
        print("失败清单：")
        for r in failed:
            print("  - %s（%s）" % (r["file_name"], r["cos_code"] or r["http_status"]))
        print("注意：失败项**尚未入库**，修复后需重新 create_media → 本脚本 → add_knowledge。")

    if args.report:
        Path(args.report).write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print("报告已写入：%s" % args.report)

    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())

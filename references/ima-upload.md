# ima 知识库上传规范（ima-upload）

> 目标：把已生成的**三份交付物**（讲书逐字稿 `.md` + 思维导图大纲 `.md` + 知识图谱 `.html`）上传到用户的 ima 个人知识库，作为「读完一本书就沉淀一份」的长期语料。
> 上传是**三步协议**，缺任何一步都不算入库成功。本文件说明三步的调用方式、参数、错误分类与验收口径。

## 一、前提与边界

| 项 | 约定 |
| --- | --- |
| 连接器 | `ima-mcp`（ima 个人版）。若同时连了「ima（司内版）」，按 `ima-mcp` skill 的规则先确认用哪一侧，写操作不得默认。 |
| 目标知识库 | 默认 **「学习」**。运行时用「可添加知识库」列表**按名称解析 ID**，禁止硬编码 ID（库重建后 ID 会变）。 |
| 上传内容 | **三份交付物**：`<书名>_讲书逐字稿.md`、`<书名>_思维导图大纲.md`、`<书名>_知识图谱.html`。 |
| 不上传 | `<书名>_extracted.txt`（原始全文，版权风险 + 污染语料库）、`_qc/` 质检截图、临时 jobs/报告文件。 |
| 时机 | 讲稿**字数校验通过**、导图**顺序与质检通过**、图谱 **`html_qc.py --lint` 零失败且逐图看过**，且三份都已写入工作目录之后再上传。 |

## 二、三步协议

```
① create_media（MCP 工具）    → media_id + 上传凭据（两种形态之一）
② 上传到对象存储（本地脚本）  → 文件真正落盘（HTTP 200）
③ add_knowledge（MCP 工具）   → 挂到知识库，后台异步解析成可检索内容
```

| 步骤 | 执行者 | 工具 | 成功标志 |
| --- | --- | --- | --- |
| ① 建 media | 智能体 | `create_media` | 返回 `media_id` + 上传凭据 |
| ② 传文件 | 本地脚本 | `scripts/ima_cos_upload.py` | 每项 `OK ... 200`，退出码 0 |
| ③ 入库 | 智能体 | `add_knowledge` | 返回 `media_id` 回执 |

### create_media 的两种返回形态（脚本都支持）

| 形态 | 返回字段 | 任务文件写法 |
| --- | --- | --- |
| **A. 预签名直传**（新，`upload_mode=1`） | `upload_url.presigned_url` + `auth_headers` | 任务项写 `presigned_url` 与 `auth_headers` |
| **B. COS 临时凭证**（旧，`upload_mode=0`） | `cos_credential`（token / secret_id / secret_key / cos_key…） | 任务项写 `cred` 字段，由脚本签名 |

> 判断方法：返回里有 `presigned_url`（或 `upload_url.presigned_url`）就走 A；否则看有没有 `cos_credential` 走 B。
> **不要看到没有 `cos_credential` 就以为失败**——那只是换成了预签名形态。

> **最容易犯的错**：只做了 ① 就向用户报告「已存入知识库」。此时知识库里只有一个空壳 media，正文并没有上传，检索永远搜不到。

## 三、第 1 步：create_media

参数（**每个文件一次调用**，不能复用到第二个文件）：

| 参数 | 取值要求 |
| --- | --- |
| `knowledge_base_id` | 第 0 步按名称解析出的 ID |
| `file_name` | 带扩展名的完整文件名，用交付物原文件名 |
| `file_ext` | `md`（讲稿/导图）、`html`（知识图谱） |
| `file_size` | **必须与磁盘文件字节数完全一致**（服务端据此校验），用 `os.path.getsize` 取，不要估算 |
| `content_type` | `.md → text/markdown`；其他类型见下表，**禁止用 `application/octet-stream` 兜底** |

返回的 `cos_credential` 含：`token`、`secret_id`、`secret_key`、`start_time`、`expired_time`、`bucket_name`、`region`、`cos_key`（另有 `appid`、`custom_domain`，上传用不到）。

常用 MIME 对照：`pdf→application/pdf`、`docx→application/vnd.openxmlformats-officedocument.wordprocessingml.document`、`pptx→…presentationml.presentation`、`xlsx→…spreadsheetml.sheet`、`txt→text/plain`、`csv→text/csv`、`md/markdown→text/markdown`、**`html/htm→text/html`**、`epub→application/epub+zip`、`png→image/png`、`jpg→image/jpeg`。

**三份交付物的参数**：

| 文件 | `file_ext` | `content_type` |
| --- | --- | --- |
| `<书名>_讲书逐字稿.md` | `md` | `text/markdown` |
| `<书名>_思维导图大纲.md` | `md` | `text/markdown` |
| `<书名>_知识图谱.html` | `html` | `text/html` |

> 知识图谱是 100–200KB 的单文件 HTML，上传前先跑 `html_qc.py --lint` 确认零外链——否则入库后打开是一堆破图。

## 四、第 2 步：上传到 COS（脚本）

把每次 `create_media` 的返回值写进一个任务文件，然后交给脚本，**不要自己手写 HTTP 请求**：

**形态 A：预签名直传（现在的默认）**

```json
[
  {
    "file_name": "《原子习惯》_知识图谱.html",
    "local_path": "D:/work/原子习惯_知识图谱.html",
    "media_id": "markdown_cls1_xxx",
    "file_size": 152340,
    "content_type": "text/html",
    "presigned_url": "https://ima-share-kb-1258344701.cos.ap-shanghai.myqcloud.com/5/xxx.html?q-sign-algorithm=sha1&...",
    "auth_headers": { "Authorization": "q-sign-algorithm=sha1&q-ak=...", "x-cos-security-token": "..." }
  }
]
```

**形态 B：COS 临时凭证（兼容旧返回）**

```json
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
```

> 预签名模式下 `auth_headers` 必须**原样携带**（尤其 `Authorization` 与 `x-cos-security-token`），不要增删改；`Content-Length` 交给脚本按实际字节数写，手填会冲突。
> 三份文件可以混用两种形态，写进同一个数组即可。

```bash
# 正式上传（推荐：一次传三份，--report 留证据）
python scripts/ima_cos_upload.py --jobs ima_jobs.json --report ima_report.json
# 仅校验任务文件（不发请求）
python scripts/ima_cos_upload.py --jobs ima_jobs.json --check-only
# 本地演练：打印签名与请求头（token 打码），不发请求
python scripts/ima_cos_upload.py --jobs ima_jobs.json --dry-run
```

脚本行为：

- **形态分流**：任务项有 `presigned_url` → 原样带 `auth_headers` 发 PUT（不自行签名）；没有则走 COS 签名 v5（优先 `cos-python-sdk-v5`，未安装用内置签名，纯标准库）。两条路径都已实测可达 HTTP 200。
- 上传前逐项校验：文件存在、非空、`file_size` 与实际一致、`cred` 字段齐全。**任一项有问题直接中止**（退出码 2），避免半真半假的上传。
- 网络类 / 5xx 错误自动重试（`--retries`，默认 1 次）；**凭证类错误不重试**，直接标记 `need_new_media`。
- 退出码：`0` 全部成功 / `1` 有失败项 / `2` 任务文件本身有问题。

## 五、第 3 步：add_knowledge

| 参数 | 取值 |
| --- | --- |
| `knowledge_base_id` | 同第 1 步 |
| `media_id` | 第 1 步返回值（第 2 步上传成功后才有内容） |
| `duplicate_name_strategy` | 首次导入用 `DUPLICATE_NAME_STRATEGY_SAVE`；**重跑同一本书**用 `DUPLICATE_NAME_STRATEGY_REPLACE`（覆盖更新）或 `..._CANCEL`（跳过） |

## 六、上传前查重（可选但推荐）

同一本书重复生成时，先查库里是否已有同名条目，避免出现两份：

1. `get_knowledge_list(knowledge_base_id, limit=50)` —— **`limit` 上限是 50，传更大值会报参数错误**；条目多时用 `next_cursor` 翻页。
2. 用返回的 `title` 与本次文件名比对。
3. 命中则对**对应文件**改用 `REPLACE`（内容更新）或直接跳过；三份各自独立判断，不要因为讲稿重跑就顺手替换掉没变的图谱。

## 七、错误处置（重要）

先用「不带鉴权的探针」区分两类问题，再决定动作：

| 现象 | 含义 | 处置 |
| --- | --- | --- |
| 不带 `Authorization` 请求 COS → `AccessDenied`；带上该套 AKID → `InvalidAccessKeyId` | **这套凭证已作废**（并非签名写错） | **重新 `create_media` 拿新凭证**，再跑脚本。这是一次性偶发问题，重建即可通过 |
| `SignatureDoesNotMatch` | 签名头与请求不一致 | 检查 `content_type` / `cos_key` 是否被改动；不要手工拼签名，直接用脚本 |
| `RequestTimeTooSkewed` | 凭证时间窗不对 | 重新 `create_media`（凭证有效期约 12 小时，跨天会失效） |
| `NoSuchBucket` | region 或 bucket 与凭证不符 | 直接使用返回的 `region` / `bucket_name`，不要替换 |
| 脚本退出码 1，个别文件失败 | 部分成功 | **只重传失败项**，不要整批重提（会产生重复 media） |
| `add_knowledge` 报参数/权限错 | 库不可写或无权限 | 回到「可添加知识库」列表重选目标库，不要反复重试同一个库 |

> 判定口诀：**签名错会报 `SignatureDoesNotMatch`；报 `InvalidAccessKeyId` 就是凭证本身不可用，去重建 media，别改代码。**

## 八、验收（必须做）

1. 上传后 `get_knowledge_list` 核对：**三份**全部出现（讲稿 / 导图 / 图谱），且 `knowledge_total_size` 数值 = 库里应有的条目总数。
2. **解析是异步的**：`media_state` 会经历 `1（解析中）→ 2（解析成功 / parse_progress=100）`。刚入库时部分条目仍是 1 属正常，不要误报失败；如需可检索，提示用户等几分钟。
3. 向用户复述：**存进了哪个库、成功几条、失败几条、失败原因**，不要笼统说「已处理」。

## 八点五、HTML 入不了库怎么办

若 `create_media` 明确拒绝 `html` 扩展名（返回不支持的格式），不要换库、不要改成 `.txt` 硬塞，按下面降级：

```bash
"<Chrome/Edge 可执行文件>" --headless=new --disable-gpu --no-pdf-header-footer \
    --print-to-pdf="<书名>_知识图谱.pdf" "file:///<URL 转义后的绝对路径>"
```

然后把这个 PDF 当作第三份文件走同一套三步协议（`file_ext=pdf`、`content_type=application/pdf`），并在汇报里**明确写明「知识图谱以 PDF 形式入库」**，不要含糊成「已上传」。

## 九、禁止事项

- ❌ 只 `create_media` 不传文件就报告「已入库」。
- ❌ 把 `*_extracted.txt` 一起传（原始全文不入库）；`_qc/` 截图同样不入库。
- ❌ 三份漏传其中一份就报「已全部入库」（最常见的是漏掉知识图谱）。
- ❌ 硬编码 `knowledge_base_id`，或凭库名猜 ID。
- ❌ 一个 `media_id` 配多个文件 / 复用别的文件的 `cos_key`。
- ❌ `file_size` 估算或沿用旧值（必须与磁盘一致）。
- ❌ 失败后整批重提造成重复入库。
- ❌ 把 `cos_credential`（token/secret_key）写进交付物、日志或对话总结里；临时 jobs 文件用完即删。

# 精读讲书大师 · Book Lecture Master

> 上传一本书，产出一套「能讲、能查、能看懂」的读书成果：**90 分钟讲书逐字稿 + 结构化思维导图 + 可视化知识图谱**，并自动归档到 Obsidian 与 ima 知识库。

<p>
  <img alt="Agent Skill" src="https://img.shields.io/badge/Agent%20Skill-SKILL.md-4B32C3">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.8%2B-3776AB">
  <img alt="Format" src="https://img.shields.io/badge/output-md%20%2B%20single--file%20html-0A66C2">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-lightgrey">
</p>

---

## 这是什么

Book Lecture Master 是一个**开放标准 Agent Skill**（`SKILL.md` + YAML frontmatter），把「精读一本书」拆成一条可验收的流水线。

它面向**没读过这本书的人**，用樊登 / 得到式的口语讲解把书讲透；同时把书里的观点、案例、金句、思维模型、方法、工具整理成一套**个人行动系统**；最后画成一条**可以滚动阅读的视觉动线**。

三份产出分工明确，互为补充而非互相复制：

| 交付物 | 文件 | 解决的问题 | 关键指标 |
| --- | --- | --- | --- |
| 讲书逐字稿 | `<书名>_讲书逐字稿.md` | **讲透**每一段 | ≥ 22500 字（≈90 分钟），无上限 |
| 思维导图大纲 | `<书名>_思维导图大纲.md` | **查全**每个可复用件 | 9 个模块，模型 ≤6 / 方法 ≤4 / 工具 ≤5 |
| 知识图谱 | `<书名>_知识图谱.html` | **看懂**它们之间的关系 | 单文件 HTML，主线 3800–7000 字，展开 ≤15000 字 |

此外还会产出两份**过程物**（B2 图谱提炼单、提取文本），它们不交付、不入库。

---

## 为什么不是「又一个读书笔记工具」

大多数 AI 读书产出会掉进三个坑，这个仓库的规则就是围着它们设计的：

**① 讲得太短，等于没讲。**
字数下限锁死在 22500 字（250 字/分钟 × 90 分钟），**只判下限、不设上限**——书越难懂就讲得越长，写到 4 万字也算合格。判断标准是「有没有把书讲清楚」，不是「有没有写够」。

**② 图谱变成讲稿的复印件。**
新增 **B2 提炼层**作为唯一供料源，切断「图谱 ← 讲稿」的继承链。讲稿里 ≥20 字且相似度 ≥0.6 的段落会被脚本判为搬运，直接卡住流程。

**③ 长文生成到一半就塌陷。**
22500+ 字禁止一次性生成：先落骨架 → 再分批写内容包 → 一次批量落盘。接近输出上限时主动中断，等你说「继续」，而不是压缩内容硬写完。

还有两条是「整理者的价值」所在：

- **边界必须写**：不适用场景、常见误坑、幸存者偏差单独成节——作者通常不写这些，凡是整理者自己的判断必须显式标注「我加的」。
- **防幻觉**：模型卡的底层结构必须带溯源三态 `（第X章）` / `（归纳）` / `（书中未明确，以下为推演）`；读者个人经历一律留 `【待填写】`，不伪造。

---

## 快速开始

### 1. 安装技能

本 skill 遵循 **Agent Skills 开放标准**，同一份文件可直接用于 Claude Code、Codex CLI、Trae、Cursor、OpenClaw、WorkBuddy，无需改格式。把整个 `book-lecture-master/` 目录放到对应位置即可：

| 智能体 | 个人（全局）目录 | 项目目录 |
| --- | --- | --- |
| Claude Code | `~/.claude/skills/book-lecture-master/` | `.claude/skills/` |
| Codex CLI | `~/.codex/skills/book-lecture-master/` | `.codex/skills/` |
| Trae / Trae Work | `~/.trae/skills/book-lecture-master/` | `.trae/skills/` |
| Cursor | `~/.cursor/skills/book-lecture-master/` | `.cursor/skills/` |
| OpenClaw | `~/.openclaw/skills/book-lecture-master/` | `.openclaw/skills/` |
| WorkBuddy | `~/.workbuddy/skills/book-lecture-master/` | — |

```bash
git clone https://github.com/mcdull0221/book-lecture-master.git
cp -r book-lecture-master ~/.claude/skills/        # 换成你的平台目录
```

- **Trae**：设置 → 规则与技能 → 上传（支持 `.zip` / `.skill` / 直接导入 `SKILL.md`）
- 多数平台在新增技能后需要**重启或新开会话**才生效

### 2. 安装依赖

```bash
pip install -r requirements.txt
# 等价于：
# pip install pdfminer.six ebooklib beautifulsoup4 python-docx chardet
```

> 存档、上传、质检、批量落盘等脚本只用 Python 标准库；上面的依赖仅用于文本提取。

### 3. 开始用

对智能体说一句话，并附上书籍文件（`pdf / epub / txt / docx / mobi / azw3`）：

> 「帮我讲这本书」「做一篇 90 分钟讲书稿」「樊登式解读这本书」

也可以只给书名让它联网解读（精度会下降）。产出默认落在当前工作目录，随后进入 Obsidian 与 ima 归档。

---

## 工作流：七阶段串行

阶段之间是**内容依赖串行**，不要求在同一上下文里跑完——按性能预算把阶段分给子 Agent，主 Agent 只做编排与验收。

```mermaid
flowchart TD
    A["A · 准备与文本提取<br/>成本打点 → extract_book.py"] --> B["B · 全书精读与结构化<br/>章节纪要 / 主逻辑 / 模型清单"]
    B --> B2["B2 · 图谱提炼层<br/>只服务知识图谱的 7 节提炼单"]
    B2 --> C["C · 三级讲书大纲<br/>L1 配额合计 ≥22500"]
    C --> D["D · 逐字稿撰写<br/>分批落盘 + word_count 校验"]
    D --> E["E · 思维导图<br/>九模块 / 三类卡 / 分批填充"]
    E --> F["F · 知识图谱 HTML<br/>init-graph → 逐区块填充 → 质检"]
    F --> G["G · 归档分发<br/>Obsidian + ima + 成本验收"]
```

**硬门槛（不通过不进下一阶段）**

| 关口 | 条件 | 校验脚本 |
| --- | --- | --- |
| B → B2 | 每章有纪要、≥20 个案例、≥30 条金句、模型逐个提炼 | 人工 |
| B2 → F | 七节齐全、模型 0–5 且四要素齐、金句 5–8、案例 3–5 | `graph_essence_check.py` |
| D → E | 字数 ≥22500（≈90 分钟） | `word_count_check.py` |
| F → G | `--lint` 0 失败、交付自检 0 FAIL、逐图看过 | `html_qc.py`、`graph_audit.py` |
| G | 三份都真的入库、成本达标 | `cost_report.py --since-mark` |

---

## 三份交付物长什么样

### 讲书逐字稿

八段式结构（见 `references/manuscript-structure.md`），先写三级大纲再落笔：L1 段落 + 字数配额、L2 小节 + 对应章节、L3 观点 / 案例 / 金句 / 钩子。默认樊登风格，可指定得到风格。

**反注水**：长度只能靠「更多案例 / 更细的论证推演 / 更多学以致用迁移」撑出来，不靠重复观点、拉长句式、堆过渡语。

### 思维导图 = 个人行动系统

九个模块分三层：

| 层 | 模块 | 与讲稿的关系 |
| --- | --- | --- |
| 导航层 | 〇 一页纸总览 | 全书级信息 |
| 同源一致层 | 一 核心观点 / 二 关键案例 / 三 金句摘录 / 七 行动建议 | 与逐字稿一一对应 |
| 个人内化层 | 四 思维模型卡 / 五 方法 SOP 卡 / 六 工具卡 / 八 7 天行动实验 | 导图增量，源自原书 |

从「作者说了什么」升级为「我能用什么」：模型不只写名字，而是给底层结构 / 使用背景 / 适用条件 / 不适用条件 / 误用警示 / 书中案例 / 我的案例；方法与工具分开建卡；金句配「我的转述」（费曼输出）；行动落到 SOP + 7 天最小实验 + 复盘模板。

面向 Obsidian 渲染优化：`####` 卡片进大纲面板、`[[#卡片标题]]` 内链跳转、表格前后留空行、YAML frontmatter 与讲书稿同口径。

> 升级前后对照见 [`assets/sample/影响力-导图样例.html`](assets/sample/影响力-导图样例.html)（浏览器直接打开）。

### 知识图谱 = 一条可以滚动的视觉动线

单个 HTML 文件，双击即开，零外链、离线可用。11 个区块：Hero → 核心 → 三条主张 → 方法论精讲 → 边界与坑 → 收束 → 今晚就能做 → 索引 → 页脚。

- **自足**：默认读者没读过原书，概念给大白话、案例给五要素、每章有承接与交棒
- **不新增事实**：每个数字、案例、引语都能在讲稿或导图里对上
- **图形语言**：结构关系才用 SVG（必须有箭头或轴线），需要逐字阅读的内容用 HTML grid
- **版式硬规矩**：每区块折叠外 ≤3 段、单段 ≤120 字、单区块 ≤900 字，深度补充一律进原生 `<details>`

> 完整成品见 [`assets/sample/知识图谱样例.html`](assets/sample/知识图谱样例.html)。
> ⚠️ 约 240KB，**仅供浏览器打开查看，禁止整文件 Read**——骨架由 `init-graph` 注入，组件契约看 [`assets/sample/骨架类名清单.md`](assets/sample/骨架类名清单.md)。

---

## 目录结构

```
book-lecture-master/
├── SKILL.md                        # 主指令：触发描述 + 七阶段串行工作流
├── README.md                       # 本文件
├── requirements.txt                # Python 依赖
├── references/                     # 11 份阶段级规范（进入该阶段前必读）
│   ├── performance-budget.md       # 动工前第一个读：成本公式 + R1–R5
│   ├── chunked-reading.md          # 分块精读策略
│   ├── manuscript-structure.md     # 八段式讲书结构
│   ├── lecture-style.md            # 樊登/得到风格 + 口语化规则
│   ├── mental-models.md            # 思维模型提炼手册
│   ├── mindmap-format.md           # 导图九模块 + Obsidian 排版
│   ├── mindmap-enrichment.md       # 三类卡字段 + 完整《影响力》范例
│   ├── graph-essence.md            # B2 提炼单规范
│   ├── knowledge-graph.md          # 图谱 11 区块 + 版式硬规矩 + QA Gate
│   ├── obsidian-archive.md         # Obsidian 存档规范
│   └── ima-upload.md               # ima 入库三步协议
├── scripts/                        # 10 个脚本 + 1 份哈希基线
│   ├── extract_book.py             # 全书文本提取（含 --index 章节索引）
│   ├── word_count_check.py         # 字数 / 时长校验（只判下限）
│   ├── assemble_deliverables.py    # 内容包批量落盘 / init-graph / check
│   ├── graph_essence_check.py      # B2 提炼单校验
│   ├── html_qc.py                  # 图谱质检：triage / lint / CDP 截图
│   ├── graph_audit.py              # 图谱交付自检（QA Gate）
│   ├── save_to_obsidian.py         # Obsidian 存档（纯标准库）
│   ├── ima_cos_upload.py           # ima 上传（预签名直传 / COS 签名 v5）
│   ├── cost_report.py              # token 消耗验收（增量口径）
│   ├── check_integrity.py          # 维护工具：保护文件哈希校验
│   └── integrity_baseline.json
└── assets/sample/
    ├── 知识图谱骨架.css             # 设计系统（脚本注入，模型不读）
    ├── 知识图谱交互.js              # 进场 / 进度 / 导航（脚本注入，模型不读）
    ├── 骨架类名清单.md              # 组件契约（必读）
    ├── 知识图谱样例.html            # 完整成品（约 240KB）
    └── 影响力-导图样例.html         # 导图升级前后对照
```

---

## 脚本速查

| 脚本 | 用途 | 何时调用 |
| --- | --- | --- |
| `extract_book.py` | 从 pdf/epub/txt/docx/mobi/azw3 提取全文，自动切章，`--index` 出章节索引 | 阶段 A 必调用 |
| `word_count_check.py` | 剔除 Markdown 后统中文字数、折算时长，未达 22500 字非零退出 | 阶段 D 必调用 |
| `assemble_deliverables.py` | `init-graph` 注入骨架 / `fill` 批量落盘 / `check` 一致性 | 阶段 D–F 优先用 |
| `graph_essence_check.py` | B2 提炼单七节齐全、字数上限、模型四要素、金句案例数量 | 阶段 B2 必调用 |
| `html_qc.py` | `--triage` 文本体检、`--lint` 静态检查、`--shots` 按选择器截图 + 溢出检测 | 阶段 F 必调用 |
| `graph_audit.py` | 数字一致性、索引回溯、死类名、段落数、模型漏项 | 阶段 F 截图前必跑 |
| `save_to_obsidian.py` | 按类型存档 + frontmatter 合并 + 幂等维护 `00_读书索引.md` | 阶段 G1 必调用 |
| `ima_cos_upload.py` | 入库第 2 步：上传到对象存储，支持 `--check-only` / `--dry-run` | 阶段 G2 必调用 |
| `cost_report.py` | `--mark` 开工打点 / `--since-mark` 读增量，跨会话去重 | 阶段 A 与 G3 |
| `check_integrity.py` | 哈希比对讲稿管线保护文件 | 仅维护时 |

---

## 可选配置

### Obsidian 存档

产出按 `讲书稿/`、`思维导图/` 分类存档，自动维护 `00_读书索引.md`（MOC）。vault 路径优先级：

1. 命令行 `--vault` 参数
2. 环境变量 `OBSIDIAN_VAULT`
3. 默认回退 `~/Documents/Knowledge`

```bash
# Windows
setx OBSIDIAN_VAULT "D:/YourVault/Knowledge"
# macOS / Linux
export OBSIDIAN_VAULT="$HOME/path/to/vault"

python scripts/save_to_obsidian.py \
    --lecture "<书名>_讲书逐字稿.md" \
    --mindmap "<书名>_思维导图大纲.md" \
    --title "<书名>" --author "<作者>" --tags "认知,沟通"
```

存档脚本会**先剥离输入文件自带的 frontmatter，再写入标准 frontmatter**：`书名/作者/类型/日期` 以参数为准，`tags` 取并集，源文件独有字段（如 `状态`）原样保留——不会出现两份 `---`。

### ima 知识库上传

三份交付物默认上传到 ima **「学习」** 库（可指定其他库）。这是**三步协议**，缺一步都不算入库：

| 步骤 | 谁执行 | 做什么 | 成功标志 |
| --- | --- | --- | --- |
| ① `create_media` | 智能体（MCP） | 建 media，拿上传凭据 | 返回 `presigned_url` 或 `cos_credential` |
| ② 上传 | `ima_cos_upload.py` | 文件真正进对象存储 | 每项 `OK … 200`，退出码 0 |
| ③ `add_knowledge` | 智能体（MCP） | 挂到知识库并后台解析 | 返回 `media_id` 回执 |

```bash
python scripts/ima_cos_upload.py --jobs ima_jobs.json --check-only   # 只校验任务文件
python scripts/ima_cos_upload.py --jobs ima_jobs.json --dry-run      # 打印签名，不发请求
python scripts/ima_cos_upload.py --jobs ima_jobs.json --report ima_report.json
```

- 前提：已连接 ima 连接器（`ima-mcp`）
- `InvalidAccessKeyId` = 凭证已作废（不是签名写错）→ 重新 `create_media` 换新凭证
- `media_state=1` 表示后台解析中，属正常；完成后变 `2`（`parse_progress=100`）
- 完整协议与降级方案（html 被拒时转 PDF）见 `references/ima-upload.md`

---

## 性能预算

成本 ≈ **请求数 × 平均上下文长度**，与输出字数几乎无关。实测解读一本书曾产生 **114 次请求 / 3047 万 prompt tokens**，而真正的新内容只有 8.9 万 token（0.3%）。

默认预算：**≤40 请求 / prompt ≤300 万 / 单次峰值 ≤10 万**。实现靠五条规则（`references/performance-budget.md` R1–R5）：阶段级子 Agent 隔离上下文、内容包批量落盘、骨架与 CSS 由脚本注入、视觉质检隔离、一次通过不返工。

```bash
# 开工打点
python scripts/cost_report.py --mark --mark-label "<书名>" --workspace "<工作目录>"
# 验收增量
python scripts/cost_report.py --since-mark --workspace "<工作目录>"
```

> 预算是**成本上限**，不改变任何内容标准：22500 字下限、案例与金句密度、模型卡数量、`--lint` 与截图质检一项不减。

---

## 常见问题

**Q：能处理多长的书？**
默认按章节边界截断到 40 万字符，正文优先、跳过工具 / 附录 / 参考文献。低于 3000 字会先确认是否选错书，确认后走「薄书模式」（体量说明，案例密度可降，字数不降）。

**Q：一定要用 Obsidian / ima 吗？**
不。明确说「只要文件、不入库」就跳过 G 阶段的归档分发，三份交付物留在当前工作目录。

**Q：支持 mobi / azw3 吗？**
尽力用 `mobi` 库解析，失败时提示转 epub/txt，或走联网降级。

**Q：为什么字数远超 90 分钟也算合格？**
「把书讲清楚」优先于控制时长。90 分钟是**下限**，不是目标。

**Q：可以只出图谱不出讲稿吗？**
不建议。图谱的供料来自 B2 提炼层，而 B2 依赖 B 阶段的精读；跳过讲稿会失去交叉校验，「三份同源」就断了。

---

## 维护说明（普通用户可忽略）

`SKILL.md` 的阶段 A–D 与下列 8 个文件共同构成「讲书逐字稿管线」，属于**保护文件**，导图相关改动不得波及：

```
references/chunked-reading.md    references/manuscript-structure.md
references/lecture-style.md      references/mental-models.md
references/obsidian-archive.md
scripts/extract_book.py          scripts/word_count_check.py
scripts/save_to_obsidian.py
```

可自由迭代：阶段 E / F / G、`references/mindmap-*.md`、`knowledge-graph.md`、`ima-upload.md`、`ima_cos_upload.py`、`html_qc.py`。改动后用哈希校验确认管线未被误伤：

```bash
python scripts/check_integrity.py --verbose   # 一致则退出码 0
python scripts/check_integrity.py --update    # 仅在有意改动保护文件、且回归通过后重设基线
```

---

## 注意事项

- **版权边界**：讲书稿是「评论 + 解读」而非原文复制；直接引语每次 ≤200 字，全书引用总量 ≤原文 5%
- **三份同源**：图谱里的数字与案例必须与讲稿、导图对得上，不得出现「只有图谱里有」的新事实
- **HTML 零外链**：不引用 CDN、网络字体、外部图片或脚本，必须单文件可离线打开
- **图谱必须看图**：`--lint` 通过只代表结构没问题，排版要逐张截图看过才算完成
- **忠实原书**：观点、案例、金句均须来自原书或其可靠转述，外部资料须标注来源

---

## License

MIT

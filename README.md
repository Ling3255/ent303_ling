# CiteCheck

两个功能：**引用核查**和**正确性检测**（见下文）。

引用核查帮研究生在交综述、开组会、写开题之前，逐句核对 AI 或自己写的文字是否被所引论文支持，以及文中比较的结果是否在相同条件下测得。

第一版是网页：贴一段文字（≤ 1,500 字），附上最多 5 篇论文（PDF / DOI / arXiv 编号），得到逐句的三层检查报告：

| 层次 | 检查什么 | 结果标签 |
| --- | --- | --- |
| ① 来源 | 论文是否存在、是否正式发表 | 存在 / 预印本 / 找不到 |
| ② 支持 | 说法和数字原文里有没有 | 原文支持 / 原文没有 / 说法相反 / 数字不一致 |
| ③ 可比 | 被比较的两个结果测试条件是否一致 | 条件一致 / 有差异但通常不影响 / 有差异且可能影响结论 |

每个结果都附原文段落和页码，可以跳到 PDF 对应页并高亮。系统只提示差异，从不宣称两个结果可以放心比较。

## 快速开始

### 方式一：Docker（服务器部署用）

```bash
cp .env.example .env        # 填 LLM_API_KEY（DeepSeek）和 CONTACT_EMAIL
docker compose up -d --build
# 打开 http://localhost:8080
```

会启动 4 个服务：PostgreSQL、GROBID（PDF 解析，至少 4 GB 内存）、FastAPI 后端、Nginx + 前端。

### 方式二：本地开发

后端（Python 3.11）：

```bash
cd backend
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload          # http://localhost:8000/docs 是接口文档
```

前端（Node 20+）：

```bash
cd frontend
npm install
npm run dev                            # http://localhost:5173，/api 自动转发到 8000
```

不配置任何外部服务也能跑通：没有 `LLM_API_KEY` 时用规则模式，没有 GROBID 时用 pypdf 简易解析，数据库默认 SQLite。
想要更好的 PDF 解析，可以单独起一个 GROBID：`docker run -p 8070:8070 lfoppiano/grobid:0.8.1`，然后设置 `GROBID_URL=http://localhost:8070`。

## 目录结构

```
backend/
  app/
    main.py              接口（/api/split、/api/papers、/api/checks …）
    services.py          论文入库（后台线程）、上传文件 7 天清理
    llm.py               大模型封装（OpenAI 兼容，DeepSeek / 通义千问只改环境变量）
    db.py                数据表：papers、condition_cache、checks、feedback、users、sessions
    auth.py              学校邮箱验证码登录、每月次数上限
    pipeline/
      papers.py          第 1 步 读取论文：找开放全文，GROBID / pypdf 解析成带页码的段落
      sources.py         第 2 步 核对来源：Crossref、OpenAlex、arXiv、DBLP
      sentences.py       第 3 步 拆句、标出含数字 / 比较 / 引用的句子
      claims.py          第 3 步 识别论断并对应到论文（大模型，规则兜底）
      retrieval.py       第 4 步 查找段落：bge-m3 或 BM25 + 数字精确匹配
      support.py         第 5 步 判断支持并抽取五个条件字段；evidence.py 核对原句是否真实存在
      comparability.py   第 6 步 按规则文件判断可比
      runner.py          把 7 步串起来、生成报告、条件缓存
    rules/
      comparability.yaml 可比规则（不写代码也能改，重启后端生效）
      benchmarks.yaml    三个方向的数据集 / 划分 / 指标词表
  tests/                 自动测试（含 Whisper 例子端到端）
  eval/                  实验 2、3 的回归评测脚本和样例数据
frontend/
  src/pages/NewCheck.jsx     上传页：贴文字 → 加论文 → 确认句子
  src/pages/Report.jsx       报告页：进度、逐句颜色、三层结果
  src/components/PdfViewer.jsx  PDF.js 预览，跳页并高亮原文
  src/pages/PrintReport.jsx  一页证据单（浏览器打印存为 PDF）
  src/pages/History.jsx      我的检查记录
  src/auth.jsx               登录状态；components/LoginModal.jsx 登录框
```

## 界面语言（中文 / English）

右上角的“中 / EN”按钮切换界面语言，选择保存在浏览器里。

- 前端的固定文字在 `frontend/src/i18n.jsx` 的 `zh` / `en` 两个字典里，新增文字时两边都要加同一个 key。
- 后端返回给前端的提示（报告里的标签、理由、提示、错误信息）都是 `{"zh": ..., "en": ...}`，前端按当前语言显示，所以已生成的报告也能随时切换。
- 大模型的解释同时要求输出中文和英文（`explanation` / `explanation_en`）。
- **英文界面不出现中文：** 选英文的同学可能看不懂中文，所以系统文字一律有英文版。大模型漏写英文、规则文件漏写 `*_en`、
  双语之前生成的旧报告，都会自动换成英文兜底句；前端还有最后一道保护，英文界面下不显示任何中文系统文字。
  `backend/tests/test_english_ui.py` 会检查报告里每段系统文字的英文版都不含中文。
  用户自己贴的文字、论文标题和原文引文属于内容，保持原样。

## 怎么改规则（给研究组）

- **可比规则**：`backend/app/rules/comparability.yaml`。`fields` 定义五个字段不一致时的默认等级；`markers` 定义“落在次要字段里、却会改变结论”的关键差异，例如零样本 vs 微调、有无语言模型、单裁剪 vs 多裁剪、oracle 段落 vs 检索段落。每条规则写明关键词和理由，理由会原样显示在报告里。
- **词表**：`backend/app/rules/benchmarks.yaml`。新增数据集、划分、指标的写法，系统就会把它们当成同一个东西（例如 `ILSVRC-2012` = `ImageNet-1k`）。
- 每段理由都有英文版（`reason_en`、`name_en` 等），界面切到英文时显示。改中文时请顺手改英文；有测试检查每条规则都写了英文。
- 改完运行 `cd backend && pytest -q`，确认没有把已有例子改坏。

## 测试与评测

```bash
cd backend
pytest -q                                                   # 单元测试 + Whisper 端到端
python -m eval.run_eval extraction eval/data/extraction_sample.jsonl --papers eval/data/papers   # 实验 2
python -m eval.run_eval sources eval/data/sources_sample.jsonl                                   # 实验 3（需联网）
```

`eval/run_eval.py` 开头写了标注文件格式。把 30 条人工标注放进 `eval/data/extraction.jsonl` 后，CI 里同样的命令会在字段正确率 < 85% 或编造率 ≥ 5% 时失败。

## 第二个功能：正确性检测

和引用核查分开，入口在首页顶部和导航栏（`/correctness`）。不对照所引论文，只看文章本身有没有写错。
可以贴文字（≤ 30,000 字），也可以上传论文 PDF；实验图片可选，最多 10 张。

| 类别 | 检查什么 | 怎么做 | 需要大模型 |
| --- | --- | --- | --- |
| 统计与计算 | t / F / r / χ² / z 检验的 p 值算得对不对；“45/120（37.5%）”这类百分比 | 用 scipy 按统计量和自由度重算 p 值，考虑四舍五入；p 值对不上记为“需要核对”，显著性结论相反记为“严重” | 否 |
| 数据一致性 | 同一个数字在摘要、正文、表格里写得不一样 | 大模型找问题，只采信能在原文里逐字找到的引文 | 是 |
| 事实与逻辑 | 有把握的事实错误、前后矛盾、结论和数据不符 | 同上，置信度低于 0.6 的不报告 | 是 |
| 引用状态 | 文中的 DOI 是否存在，是否被撤稿、发表关注声明或更正 | Crossref（含 Retraction Watch 数据）的 `updated-by` 字段，加上 OpenAlex 的 `is_retracted` | 否 |
| 图片检测 | 是否疑似 AI 生成；是否重复使用（含镜像、旋转后再用） | 读元数据里生成工具的痕迹（PNG 生成参数、IPTC `trainedAlgorithmicMedia` 等）；dHash 两两比较 | 否 |

- 代码在 `backend/app/correctness/`：`stats.py`、`llm_review.py`、`references.py`、`images.py`，由 `runner.py` 串起来。
  四项检查互不依赖，一项失败不影响其他项；没配大模型时报告里会写明哪两项没有检查。
- 上传的 PDF 和图片只在内存里处理，不落盘；数据库只保存抽出的文字和报告，报告里只留图片缩略图。
- AI 生成图片的模型检测是可选的：设置 `AI_IMAGE_MODEL`（Hugging Face 图片分类模型名）并另装 `transformers` 和 `torch` 后才运行。
  公开测评显示现有开源检测模型在真实图片上经常接近随机猜测，所以结果只作线索，元数据痕迹才算强信号。
- 两个功能共用每月免费次数。测试：`backend/tests/test_correctness.py`。

### 参考的开源项目

| 方向 | 项目 | 和我们的关系 |
| --- | --- | --- |
| 统计检验重算 | [statcheck](https://github.com/MicheleNuijten/statcheck)（R） | 判定口径参考它：考虑统计量的四舍五入，区分“不一致”和“结论相反” |
| 引用是否编造 | [refchecker](https://github.com/markrussinovich/refchecker)、[citation-hallucination-checker](https://github.com/amanatarslan270-cyber/citation-hallucination-checker) | 和引用核查第 ① 层重叠（查 Crossref / OpenAlex / DBLP）；它们只查文献是否存在，不核对内容是否被支持 |
| 撤稿检查 | [citeguard](https://github.com/wedo911/citeguard)、[Retraction-Radar](https://github.com/HelenoPaiva/Retraction-Radar) | 采用同样的数据源：Crossref `updated-by` + OpenAlex |
| 论断核查 | [SciFact](https://github.com/allenai/scifact) 及其衍生项目 | 只在固定语料库上判断支持 / 反驳；我们针对用户自己引用的论文，并多了条件可比检查 |
| 图片重复 | [SciForensics](https://github.com/Ayush-Singh-as/SciForensics)、[Image-Duplicate-Detector](https://github.com/Kukumo898/Image-Duplicate-Detector-for-research-paper) | 同样做重复 / 翻转检测；我们先用轻量的 dHash，局部拷贝检测留到下一版 |
| AI 生成图片 | [AIDE](https://github.com/shilinyan99/AIDE)、[ai-image-detector](https://github.com/lynote-ai/ai-image-detector) | 可以接到 `AI_IMAGE_MODEL` 上；作者自己的测评也说明泛化很难，所以只作参考 |

## 已实现 / 未实现

已实现（P0 + P1 全部）：文字输入与拆句、PDF / DOI / arXiv 论文输入、①②③ 三层检查、报告页、跳转 PDF 并高亮、导出证据单、“不同意”反馈入库、条件缓存、上传文件 7 天自动删除、学生账号（学校邮箱验证码登录、免费版每月 20 次、我的检查记录）。

还没做（P2，第二版）：浏览器插件、Zotero 插件、图书馆管理后台、其他学科规则。

### 学生账号

- 默认 `AUTH_REQUIRED=0`：不登录也能检查，登录后才计次数，方便内部测试。试点上线时设为 `1`。
- 登录方式：学校邮箱（`ALLOWED_EMAIL_DOMAINS`）收 6 位验证码。没配置 `SMTP_*` 时验证码会直接显示在登录框里——**正式上线前务必配置 SMTP 并设置 `DEV_SHOW_CODE=0`**。
- 只收集邮箱。

已知限制：
- 规则模式（不配大模型）只能核对含数字的论断，条件抽取较粗，仅用于开发和演示。
- 没有 GROBID 时用 pypdf 解析，表格会被压成一行文字，无法按段落坐标高亮（会退回按文字匹配高亮）。
- ICML、NeurIPS 等没有 DOI 的会议论文依赖 DBLP 判断是否正式发表；DBLP 访问失败时会显示为“预印本”。

## 合规

- 用户上传的 PDF 只用于当次检查，`UPLOAD_RETENTION_DAYS`（默认 7）天后自动删除，同时删除解析出的全文；缓存只保留抽取出的条件和短句引文。
- 只调用已备案的国产大模型（默认 DeepSeek）。
- 报告始终注明“系统只提示差异，请核对原文”。

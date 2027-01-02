# 新能源汽车销量分析报告生成系统

本项目面向我国新能源汽车月度销量分析报告编制，使用 FastAPI、Vue 3、SQLite 与 LangGraph，
将 CSV 数据校验、确定性指标计算、文本证据检索、报告撰写、自动检查、人工审核和成果导出连接为
可追踪、可恢复、可复查的 Web 流程。

当前独立开发目录：`D:\毕设\新能源汽车销量分析报告生成系统`。
课题依据为相邻目录 `D:\毕设\论文资料\新能源汽车销量分析报告生成系统设计与实现` 中的任务书、
开题报告和外文文献翻译。旧行业研究材料与原型仅作为工程迁移基础。

## 当前功能

- 月度任务：固定报告月份、统计对象、统计口径、研究说明和最大修订次数。
- CSV 数据批次：中英文表头、UTF-8、大小限制、原始文件快照、SHA-256、版本及逐行校验日志。
- 公开数据自动采集：支持公开 CSV 数据集和中汽协统计目录检索，图片报告使用本地 OCR，来源与异常随批次持久化。
- 数据校验：重复、缺失、负值、非法月份、跨对象、跨口径、报告月之后数据及单位统一。
- 确定性指标：当月销量、同比、环比、年内累计；缺基期、零基数和累计缺月返回明确原因。
- 解释性资料：PDF/TXT 上传、指定公开网页、安全重定向、文本分块和哈希去重。
- 可替换检索：默认词项基线；可选 Chroma 持久化语义索引、任务隔离、来源替换和手动重建。
- 七节点 LangGraph：月报规划、指标与证据检索、撰写、引用检查、自动审查、人工审核和保存。
- 双层自动审查：确定性硬校验优先，模型继续检查章节、数字表述和解释证据，并返回结构化问题。
- 分章长报告：正式模型路径依次撰写六个内容章节，再全局统稿生成核心摘要、去重和衔接；单次整篇生成保留为实验基线。
- 内容质量指标：非空白字符数、核心摘要、七类分析维度覆盖和精确重复段落率随检查点及实验结果保存。
- 固定月报：数据口径与来源、当月销量概况、同比环比及变化趋势、国内销量与出口、政策与产业环境、解释与局限、参考来源。
- 数字溯源：`[M:monthly]`、`[M:mom]`、`[M:yoy]`、`[M:ytd]` 关联指标快照，文本使用编号引用。
- 执行可靠性：后台队列、SSE、取消、有限修订、失败重试、检查点和服务重启恢复。
- 工作台：数据批次与错误展示、四项指标卡、趋势图、原始记录、运行事件和模型用量。
- 成果管理：人工编辑、版本冲突保护、版本对比、证据/指标快照、趋势图、Markdown/DOCX 下载及哈希校验。
- 图表交付：最近 12 个月销量趋势 PNG，网页直接预览，DOCX 内嵌同版本图片，并提供独立图片链接。
- 国内与出口分项：中汽协 OCR 按目标年月提取当月值，保存主题、占比、来源与快照；累计月份不作为当月值。
- 双面板图表：总销量曲线与国内/出口分项共用版本，缺月不连线，公开四舍五入造成的合计差异明确展示。
- 正文证据清洗：优先提取 `article-body`，去除导航、页脚、脚本和表单，减少无关文本进入模型上下文。

系统不包含销量预测或投资建议。测试 CSV 和文本均为合成样本，不作为真实权威统计；
真实公开数据、真实模型与真实嵌入服务质量仍需单独联调与评价。

## 目录

```text
backend/app/                FastAPI、业务模型、销量服务与 LangGraph 工作流
backend/tests/              后端自动化测试
frontend/                   Vue 3 前端、单元测试和 Playwright 验收
scripts/e2e_server.py        隔离的浏览器验收后端
scripts/acceptance_fixtures.py 合成 PDF/网页测试资料
docs/                       需求、架构、迁移、验收文档与开发日志
industry_research_agent.py  旧课题原型，仅作迁移参考
server.py                   旧课题服务入口，仅作迁移参考
pyproject.toml              Python 依赖与工具配置
```

## 快速启动与部署

Windows 一键创建环境并启动前后端：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_dev.ps1
```

Docker Compose：

```bash
docker compose build
docker compose up -d
```

数据、图表和导出文件的持久化位置及备份方法见[部署与使用](docs/部署与使用.md)。
完整安装和验收命令见[可复现验收](docs/可复现验收.md)。

## 本地开发

要求 Python 3.11—3.13、Node.js 22.12+（推荐 Node 24 LTS）。当前 Chroma 验收使用项目 `.venv` 中的 Python 3.13.5。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-lock.txt
# 仅运行旧课题原型时才需要额外执行：pip install -e .[legacy]
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
uvicorn app.main:app --app-dir backend --reload
```

后台执行器面向单进程本地部署，请保持一个 Uvicorn worker。
`IRA_WORKFLOW_MAX_WORKERS` 控制进程内工作线程数。

另开终端启动前端：

```powershell
Set-Location -LiteralPath 'D:\毕设\新能源汽车销量分析报告生成系统\frontend'
npm ci
npm run dev
```

访问工作台 <http://127.0.0.1:5173>，OpenAPI 位于 <http://127.0.0.1:8000/docs>。
Vite 默认代理到后端 8000 端口，可通过 `VITE_BACKEND_TARGET` 调整。

## 使用流程

1. 新建月度销量分析，选择报告月份并确认统计对象和口径。
2. 点击“自动获取公开销量”，按月检索中汽协及政府转载；也可在 `IRA_PUBLIC_SALES_DATASET_URL`
   配置公开 CSV 数据集，或下载模板手动导入。
3. 查看采集来源、异常、校验结果、指标和趋势；校验未通过时按行修正并形成新数据批次。
4. 按需添加 PDF/TXT 或指定网页作为解释性资料。
5. 点击“生成月报”，等待自动检查完成后核对指标、正文和文本证据。
6. 通过、编辑后通过或填写意见驳回；审核对象绑定具体报告版本。
7. 查阅版本差异并下载指定版本的 Markdown、DOCX 或趋势图；文件同时保存在 `data/exports/{task_id}/` 和 `data/charts/{task_id}/`。

CSV 字段如下，也支持“统计月份、统计对象、统计口径、销量、单位、来源网址、发布时间”中文表头：

```text
month,object,caliber,sales,unit,source_url,published_at
```

`month` 使用 `YYYY-MM`；`unit` 仅支持“辆”或“万辆”，入库统一为整数辆。
每行必须有无凭据的 HTTP/HTTPS 来源网址和发布日期。数据文件中的数值不会由模型重新计算。

## 当前 API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 应用与数据库健康检查 |
| POST | `/api/tasks` | 创建月度销量任务 |
| GET | `/api/tasks` | 分页和按状态筛选任务 |
| GET | `/api/tasks/{task_id}` | 查询任务详情 |
| POST | `/api/tasks/{task_id}/sales-data` | 导入 CSV 数据批次 |
| POST | `/api/tasks/{task_id}/sales-data/collect` | 自动采集公开销量并保存来源与异常 |
| GET | `/api/tasks/{task_id}/sales-data` | 查询当前批次、销量记录、校验错误、采集信息与指标 |
| POST | `/api/tasks/{task_id}/start` | 校验数据就绪后启动，返回 202 |
| POST | `/api/tasks/{task_id}/retry` | 从持久化请求/检查点恢复失败任务，返回 202 |
| POST | `/api/tasks/{task_id}/cancel` | 取消非终态任务 |
| GET | `/api/tasks/{task_id}/workflow` | 查询工作流、指标、趋势和当前草稿 |
| POST | `/api/tasks/{task_id}/reviews` | 携带 `expected_report_id` 提交人工审核，返回 202 |
| GET | `/api/tasks/{task_id}/events` | 查询任务事件 |
| GET | `/api/tasks/{task_id}/events/stream` | SSE 实时事件与断线补取 |
| GET | `/api/tasks/{task_id}/model-usages` | 查询节点级模型用量 |
| POST | `/api/tasks/{task_id}/sources/files` | 上传解释性 PDF/TXT |
| POST | `/api/tasks/{task_id}/sources/urls` | 登记公开网页来源 |
| GET | `/api/tasks/{task_id}/sources` | 查询资料列表 |
| POST | `/api/tasks/{task_id}/sources/{source_id}/process` | 抓取并解析网页 |
| POST | `/api/tasks/{task_id}/sources/reindex` | 重建当前任务的语义索引；词项模式返回说明 |
| GET | `/api/tasks/{task_id}/sources/{source_id}/chunks` | 查询证据分块 |
| GET | `/api/tasks/{task_id}/reports` | 查询报告版本及关联数据批次 |
| GET | `/api/tasks/{task_id}/reports/{report_id}/trend-chart` | 下载当前报告版本的趋势图 PNG |
| GET | `/api/tasks/{task_id}/reports/{report_id}/diff` | 报告版本逐行对比 |
| POST | `/api/tasks/{task_id}/reports/{report_id}/exports` | 导出指定版本 MD/DOCX |
| GET | `/api/tasks/{task_id}/reports/{report_id}/exports/{artifact_id}/download` | 校验后下载附件 |

## 测试与统一验收

完整验收（包含浏览器端到端）：

```powershell
.\.venv\Scripts\python.exe .\scripts\verify_project.py --e2e --browser-channel msedge
```

不使用本机 Edge 时，先执行 `npx playwright install chromium`，然后运行
`python scripts/verify_project.py --e2e`。后端覆盖率门槛为 85%，任一检查失败即返回非零状态。

也可以分别执行：

```powershell
python -m pytest -q
python -m ruff check backend scripts
Set-Location frontend
npm test
npm run build
npm run format:check
$env:E2E_BROWSER_CHANNEL = 'msedge'
npm run test:e2e
```

浏览器验收自动启动 8002 端口测试后端与 5174 端口测试前端，数据按随机 UUID 隔离在
`data/e2e`，不会使用日常开发数据库。Playwright 也可使用 Chromium：
`npx playwright install chromium` 后直接执行 `npm run test:e2e`。

## 配置与限制

- `.env`、数据库、上传文件、导出文件、本地资料与密钥均由 Git 忽略。
- `IRA_RETRIEVAL_BACKEND=chroma` 启用语义检索，需配置 `IRA_EMBEDDING_API_KEY`、
  `IRA_EMBEDDING_BASE_URL` 和 `IRA_EMBEDDING_MODEL`；默认词项模式无需嵌入密钥。
- Chroma 数据保存在 `IRA_CHROMA_DIR`（默认 `data/chroma`），嵌入使用 OpenAI-compatible `/embeddings`。
- `IRA_MAX_SALES_UPLOAD_BYTES` 默认限制 CSV 为 5 MiB；PDF/TXT 使用 `IRA_MAX_UPLOAD_BYTES`。
- `IRA_PUBLIC_SALES_DATASET_URL` 可指定公开 CSV；留空时按月检索中汽协页面。
  `IRA_PUBLIC_SALES_ALLOWED_DOMAINS` 控制采集域名白名单，`IRA_PUBLIC_SALES_DELAY_SECONDS` 控制请求间隔。
- 当前自动解析支持部分“销量达到/销售”及“产销分别完成”文本格式；不匹配或缺月份时明确提示，
  真实公开网站的连通性与版式变化需单独验收。
- 新增销量字段和新表通过启动时的幂等建表及 SQLite 加列兼容处理创建；`schema_migrations` 记录当前结构版本，健康检查返回 `schema_version`。
- 默认使用离线智能体验证完整流程。DeepSeek 通过 OpenAI-compatible 协议接入，示例配置已给出
  `https://api.deepseek.com` 和 `deepseek-chat`；在本地 `.env` 设置 `IRA_MODEL_PROVIDER=openai_compatible`
  并填写 `IRA_MODEL_API_KEY` 后，执行 `python scripts/check_model_connection.py` 进行小流量连接检查。
  趋势章节附带程序指标核验表，输出前清理占位引用与提示词数据泄露。
  真实 DeepSeek 单任务长报告、人工修正及十页 DOCX 验收结果见开发日志。
  正式月报默认执行六次分章、一次统稿和一次模型审查；章节/统稿 Token 上限分别由
  `IRA_MODEL_SECTION_MAX_TOKENS`、`IRA_MODEL_EDITOR_MAX_TOKENS` 控制。真实 API 尚未在自动化中调用。
- 使用其他 OpenAI-compatible 服务时，设置 `IRA_MODEL_PROVIDER=openai_compatible` 后，
  必须配置 `IRA_MODEL_API_KEY`、`IRA_MODEL_BASE_URL` 和 `IRA_MODEL_NAME`。
- 引用检查验证指标标识和文本编号映射，不能替代人工判断证据是否真正支持解释。
- `IRA_MODEL_MAX_ATTEMPTS` 控制单次模型调用总尝试次数，仅网络错误、限流和服务端错误自动重试；
  `IRA_MODEL_RETRY_BACKOFF_SECONDS` 控制指数退避，结构化输出错误直接进入可恢复失败状态。
- 取消采用节点边界协作停止，已发出的外部请求可能在返回或超时前继续计费。
- DOCX 内容和结构已自动化验证，并已使用 WPS 完成 3 页样本的逐页视觉验收。

## 对照实验

`experiments` 提供合成销量、证据和配置，支持单智能体与 LangGraph 两种方案的重复运行。
运行 `python scripts/run_experiments.py --config experiments/config.example.json`，
默认在 `outputs/experiments` 导出配置、数据快照、原始报告、JSONL、JSON/CSV 汇总和评价说明。
离线结果仅验证实验管线，不作为真实模型效果数据，详见[实验说明](experiments/README.md)。
可用 `scripts/export_experiment_snapshot.py` 从真实任务导出固定销量、主题与证据快照，再执行同一对照实验；
实验会按报告月过滤未来资料，并汇总主题引用覆盖率。

详细范围见[项目规划](毕业设计项目规划.md)、[需求规格说明](docs/需求规格说明.md)、
[架构设计](docs/架构设计.md)及[开发日志](docs/开发日志.md)。

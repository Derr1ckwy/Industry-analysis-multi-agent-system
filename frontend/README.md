# 销量研析 · 新能源汽车月报工作台

Vue 3 + TypeScript + Vite 单页应用，通过同源 `/api` 调用 FastAPI 后端。
用于创建新能源汽车月度销量任务、导入 CSV、核对指标与趋势、跟踪生成、人工审核和导出报告。

## 启动

要求 Node.js 22.12+（推荐 Node 24 LTS）和已安装后端依赖的 Python 环境。

先在项目根目录启动后端：

```powershell
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

另开终端进入本目录：

```powershell
npm ci
npm run dev
```

访问 `http://127.0.0.1:5173`。Vite 默认代理到后端 8000 端口，可通过 `VITE_BACKEND_TARGET` 修改。
当前面向单用户本地开发，生产构建需配合静态服务器和反向代理。

## 页面功能

- 任务中心：月份/主题、状态、统计口径、分页筛选和本页搜索。
- 新建分析：报告月份、可选标题、统计对象、统计口径、研究说明和修订上限。
- 销量数据：自动公开采集、CSV 上传与模板、原始批次、逐行错误、采集来源和 SHA-256 摘要。
- 指标趋势：当月、同比、环比、年内累计卡片，不可计算原因、SVG 趋势和原始记录表。
- 解释性资料：PDF/TXT、指定网页、处理状态、证据分块和语义索引重建。
- 生成工作台：七节点进度、SSE 重连、五秒轮询、取消和失败重试。
- 人工审核：正文编辑、意见驳回、二次确认和版本冲突保护。
- 成果：安全 Markdown、趋势图预览、版本对比、指标与文本证据、模型用量及 Markdown/DOCX 下载。

`202 Accepted` 仅表示操作已受理。网络恢复、窗口聚焦和页面重新可见会触发刷新；
任务切换和卸载会中止旧请求并关闭事件流。Markdown 经 Marked 解析后由 DOMPurify 清洗，
禁止脚本、危险属性、远程图片和嵌入表单。

## 检查与浏览器验收

```powershell
npm run build
npm test
npm run format:check
```

使用 Microsoft Edge 运行端到端验收：

```powershell
$env:E2E_BROWSER_CHANNEL = 'msedge'
npm run test:e2e
```

也可安装并使用 Playwright Chromium：

```powershell
npx playwright install chromium
npm run test:e2e
```

Playwright 自动启动 8002 端口测试后端和 5174 端口测试前端。
每条任务使用合成的 2024—2025 年月度 CSV，数据不代表真实统计；网页使用受控 HTTP 响应。
测试覆盖无效 CSV 修正、指标趋势、报告生成审核、取消恢复、PDF/网页、断网补取、
多标签页冲突、版本对比及实际文件下载。

数据与截图分别保留在 Git 忽略的 `data/e2e` 和 `frontend/test-results`。
当前验收截图同步到 `../docs/screenshots`，更多边界见项目 `docs` 中的验收说明和开发日志。

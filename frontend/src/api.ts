import type {
  Report,
  ReportDiff,
  ReportExport,
  Review,
  SalesDataset,
  Source,
  SourceChunk,
  SourceIndexResult,
  Task,
  TaskCreate,
  TaskEvent,
  TaskList,
  Usage,
  Workflow,
} from './types'

const messages: Record<string, string> = {
  task_not_found: '任务不存在，请返回任务中心。',
  report_not_found: '报告版本不存在，请刷新后重试。',
  invalid_report_comparison: '请选择早于目标版本的基准版本。',
  report_comparison_too_large: '报告超出在线对比范围，请分别下载两个版本核对原文。',
  export_not_found: '导出文件不存在，请重新导出。',
  export_unavailable: '导出文件已丢失或校验失败，请重新导出。',
  export_failed: '报告导出失败，请检查服务存储空间后重试。',
  invalid_task_transition: '任务状态已变化，请刷新后重试。',
  workflow_state_error: '当前状态暂不支持此操作，请刷新任务后重试。',
  review_version_conflict: '报告已在其他页面修订，当前审核未提交。请核对最新版本后重新审核。',
  workflow_capacity_reached: '当前执行队列已满，请稍后重试。',
  duplicate_source: '该资料已添加，请勿重复上传。',
  duplicate_sales_data: '相同内容的数据批次已存在，请修改数据后再导入。',
  unsupported_sales_file: '请选择 CSV 销量数据文件。',
  unsupported_sales_media_type: '销量文件必须使用 CSV 内容类型。',
  sales_file_too_large: '销量 CSV 超过大小限制，请拆分或精简后重试。',
  empty_sales_file: '销量 CSV 不能为空。',
  invalid_sales_encoding: '销量 CSV 必须使用 UTF-8 编码。',
  report_month_required: '请先选择报告月份。',
  auto_sales_collection_failed: '公开销量数据获取失败，请稍后重试或改用手动 CSV 导入。',
  source_operation_not_allowed: '当前任务状态不允许修改资料。',
  index_rebuild_failed: '语义索引重建失败，请检查嵌入服务配置后重试。',
  unsupported_file_type: '仅支持 PDF 和 UTF-8 TXT 文件。',
  unsupported_media_type: '文件内容类型与扩展名不匹配。',
  file_too_large: '文件超过上传大小限制。',
  empty_file: '不能上传空文件。',
  empty_document: '文件中没有可提取的文本。',
  invalid_text_encoding: '请将 TXT 文件保存为 UTF-8 编码。',
  invalid_pdf: 'PDF 无法解析，请检查文件是否完整。',
  encrypted_pdf: '暂不支持需要密码的 PDF。',
  unsafe_url: '网页地址不符合安全要求，请使用公开的 HTTP/HTTPS 网页。',
  invalid_url: '网页地址格式不正确，请检查域名和端口。',
  url_resolution_failed: '网页域名无法解析，请检查地址或网络后重试。',
  web_fetch_failed: '网页抓取失败，请检查地址或网络，然后点击“重新抓取”。',
  unsupported_web_content: '该地址不是支持的网页正文，请使用 HTML 或纯文本网页。',
  empty_web_page: '网页没有可提取的正文，可能需要登录或依赖动态加载。',
  web_page_too_large: '网页正文超过大小限制，请选择较小的页面。',
  too_many_redirects: '网页跳转次数过多，请使用最终页面地址。',
  invalid_redirect: '网页跳转地址无效，请检查原始地址。',
  invalid_web_response: '网页响应格式异常，请稍后重新抓取。',
}

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code?: string,
    public requestId?: string,
  ) {
    super(message)
  }
}

export async function request<T>(
  path: string,
  init: RequestInit = {},
  responseType: 'json' | 'blob' = 'json',
): Promise<T> {
  const headers = new Headers(init.headers)
  if (typeof init.body === 'string') headers.set('Content-Type', 'application/json')
  let response: Response
  try {
    response = await fetch(`/api${path}`, { ...init, headers })
  } catch (error) {
    if (error && typeof error === 'object' && 'name' in error && error.name === 'AbortError')
      throw error
    throw new ApiError('无法连接研究服务，请检查后端是否已启动。', 0)
  }
  if (response.ok && responseType === 'blob') return (await response.blob()) as T
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const code = data?.error?.code as string | undefined
    const message =
      (code && messages[code]) ||
      (response.status === 422
        ? '填写内容不符合要求，请检查长度、格式和必填项。'
        : response.status >= 500
          ? '研究服务暂时不可用，请稍后重试。'
          : data?.error?.message) ||
      `请求失败（${response.status}）`
    throw new ApiError(message, response.status, code, data?.error?.request_id)
  }
  if (data === null) throw new ApiError('服务返回了无法识别的响应。', response.status)
  return data as T
}

const taskPath = (id: string) => `/tasks/${encodeURIComponent(id)}`
export const api = {
  list: (query: string, signal?: AbortSignal) => request<TaskList>(`/tasks?${query}`, { signal }),
  create: (body: TaskCreate) =>
    request<Task>('/tasks', { method: 'POST', body: JSON.stringify(body) }),
  task: (id: string, signal?: AbortSignal) => request<Task>(taskPath(id), { signal }),
  workflow: (id: string, signal?: AbortSignal) =>
    request<Workflow>(`${taskPath(id)}/workflow`, { signal }),
  sources: (id: string, signal?: AbortSignal) =>
    request<Source[]>(`${taskPath(id)}/sources`, { signal }),
  events: (id: string, signal?: AbortSignal) =>
    request<TaskEvent[]>(`${taskPath(id)}/events`, { signal }),
  reports: (id: string, signal?: AbortSignal) =>
    request<Report[]>(`${taskPath(id)}/reports`, { signal }),
  reportDiff: (
    id: string,
    reportId: string,
    baseReportId: string,
    context: number,
    signal?: AbortSignal,
  ) =>
    request<ReportDiff>(
      `${taskPath(id)}/reports/${encodeURIComponent(reportId)}/diff?${new URLSearchParams({ base_report_id: baseReportId, context: String(context) })}`,
      { signal },
    ),
  exportReport: (id: string, reportId: string, format: 'md' | 'docx', signal?: AbortSignal) =>
    request<ReportExport>(`${taskPath(id)}/reports/${encodeURIComponent(reportId)}/exports`, {
      method: 'POST',
      body: JSON.stringify({ format }),
      signal,
    }),
  downloadReport: (id: string, reportId: string, artifactId: string, signal?: AbortSignal) =>
    request<Blob>(
      `${taskPath(id)}/reports/${encodeURIComponent(reportId)}/exports/${encodeURIComponent(artifactId)}/download`,
      { signal },
      'blob',
    ),
  usages: (id: string, signal?: AbortSignal) =>
    request<Usage[]>(`${taskPath(id)}/model-usages`, { signal }),
  salesData: (id: string, signal?: AbortSignal) =>
    request<SalesDataset>(`${taskPath(id)}/sales-data`, { signal }),
  uploadSalesData: (id: string, file: File) => {
    const body = new FormData()
    body.append('file', file)
    return request<SalesDataset>(`${taskPath(id)}/sales-data`, { method: 'POST', body })
  },
  collectSalesData: (id: string) =>
    request<SalesDataset>(`${taskPath(id)}/sales-data/collect`, { method: 'POST' }),
  chunks: (id: string, sourceId: string, signal?: AbortSignal) =>
    request<SourceChunk[]>(`${taskPath(id)}/sources/${encodeURIComponent(sourceId)}/chunks`, {
      signal,
    }),
  start: (id: string) => request<Workflow>(`${taskPath(id)}/start`, { method: 'POST' }),
  retry: (id: string) => request<Workflow>(`${taskPath(id)}/retry`, { method: 'POST' }),
  cancel: (id: string) => request<Task>(`${taskPath(id)}/cancel`, { method: 'POST' }),
  review: (id: string, body: Review) =>
    request<Workflow>(`${taskPath(id)}/reviews`, { method: 'POST', body: JSON.stringify(body) }),
  upload: (id: string, file: File) => {
    const body = new FormData()
    body.append('file', file)
    return request<Source>(`${taskPath(id)}/sources/files`, { method: 'POST', body })
  },
  addUrl: (id: string, url: string) =>
    request<Source>(`${taskPath(id)}/sources/urls`, {
      method: 'POST',
      body: JSON.stringify({ url }),
    }),
  process: (id: string, sourceId: string) =>
    request<Source>(`${taskPath(id)}/sources/${encodeURIComponent(sourceId)}/process`, {
      method: 'POST',
    }),
  reindexSources: (id: string) =>
    request<SourceIndexResult>(`${taskPath(id)}/sources/reindex`, { method: 'POST' }),
}

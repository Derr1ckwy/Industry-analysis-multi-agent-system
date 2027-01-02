export type TaskStatus =
  | 'created'
  | 'queued'
  | 'planning'
  | 'collecting'
  | 'writing'
  | 'verifying'
  | 'ai_review'
  | 'waiting_human'
  | 'publishing'
  | 'completed'
  | 'failed'
  | 'cancelled'

export interface TaskCreate {
  topic: string
  report_month: string | null
  statistical_object: string
  statistical_caliber: string
  research_goal: string
  audience: string
  language: 'zh-CN' | 'en-US'
  report_length: number
  time_range: string | null
  custom_outline: string[]
  max_revisions: number
}
export interface Task extends TaskCreate {
  id: string
  status: TaskStatus
  current_node: string | null
  revision_count: number
  last_error: string | null
  created_at: string
  updated_at: string
}
export interface TaskList {
  items: Task[]
  total: number
  limit: number
  offset: number
}
export interface TaskEvent {
  sequence: number
  event_type: string
  node: string | null
  message: string
  payload: Record<string, unknown>
  created_at: string
}
export interface Source {
  id: string
  task_id: string
  source_type: 'file' | 'url'
  title: string
  url: string | null
  original_filename: string | null
  processing_status: 'pending' | 'processing' | 'ready' | 'failed'
  published_at?: string | null
  chunk_count: number
  size_bytes: number | null
}
export interface SourceIndexResult {
  backend: 'lexical' | 'chroma'
  indexed_chunks: number
  message: string
}
export interface SourceChunk {
  id: string
  source_id: string
  ordinal: number
  content: string
  page_no: number | null
}
export interface Evidence {
  citation_id?: number
  source_id: string
  chunk_id: string
  source_title?: string
  quote?: string
  ordinal?: number
  page_no?: number | null
}
export interface TopicMetric {
  topic: 'domestic_sales' | 'export_sales'
  label: string
  month: string
  value: number
  unit: string
  source_url: string
  published_at: string
}
export interface Workflow {
  task_id: string
  status: TaskStatus
  current_node: string | null
  revision_count: number
  next_steps: string[]
  outline: { title: string; research_question: string }[]
  report_month: string | null
  statistical_object: string
  statistical_caliber: string
  sales_batch_id: string | null
  sales_metrics: SalesMetric[]
  sales_trend: SalesRecord[]
  topic_metrics: TopicMetric[]
  evidence_items: Evidence[]
  draft_markdown: string
  final_report: string
  citation_review: {
    passed?: boolean
    citation_coverage?: number
    warnings?: string[]
    issue_count?: number
  }
  ai_review: {
    decision?: string
    comments?: string
    scores?: Record<string, number>
    issues?: string[]
  }
  human_review: { action?: string; feedback?: string }
  metrics: {
    model_usages?: unknown
    report_quality?: {
      non_whitespace_characters: number
      core_summary_present: boolean
      analysis_dimension_coverage: number
      analysis_dimensions: Record<string, boolean>
      exact_duplicate_paragraph_rate: number
    }
  }
}
export interface Report {
  id: string
  task_id: string
  sales_batch_id?: string | null
  version: number
  trend_chart_url?: string | null
  content_md: string
  created_by: string
  status: string
  created_at: string
}
export type ReportVersionSummary = Omit<Report, 'task_id' | 'content_md'>
export interface ReportDiffLine {
  kind: 'context' | 'added' | 'removed'
  old_line: number | null
  new_line: number | null
  text: string
}
export interface ReportDiff {
  base: ReportVersionSummary | null
  target: ReportVersionSummary
  has_changes: boolean
  added_lines: number
  removed_lines: number
  unchanged_lines: number
  base_ends_with_newline: boolean
  target_ends_with_newline: boolean
  hunks: {
    old_start: number
    old_count: number
    new_start: number
    new_count: number
    lines: ReportDiffLine[]
  }[]
}
export interface Usage {
  id: number
  node: string
  model: string
  prompt_tokens: number
  completion_tokens: number
  latency_ms: number
  estimated_cost: string
}
export interface ReportExport {
  id: string
  report_version_id: string
  version: number
  report_status: string
  format: 'md' | 'docx'
  filename: string
  sha256: string
  size_bytes: number
  created_at: string
  download_url: string
}
export interface SalesValidationError {
  row: number
  field: string
  message: string
}
export interface SalesDataBatch {
  id: string
  task_id: string
  version: number
  original_filename: string
  content_hash: string
  status: 'ready' | 'rejected'
  row_count: number
  validation_errors: SalesValidationError[]
  created_at: string
}
export interface SalesRecord {
  id: string
  batch_id: string
  month: string
  statistical_object: string
  statistical_caliber: string
  sales_volume: number
  original_value: string
  original_unit: string
  source_url: string
  published_at: string
}
export interface SalesMetric {
  id: string
  batch_id: string
  metric_type: 'monthly' | 'mom' | 'yoy' | 'ytd'
  period: string
  value: number | null
  unit: '辆' | '%'
  base_period: string | null
  base_value: number | null
  status: 'calculated' | 'unavailable'
  reason: string
}
export interface SalesCollection {
  topic_metrics?: TopicMetric[]
  mode: 'public_dataset' | 'caam_crawl'
  collected_records: number
  warnings: string[]
  sources: string[]
  evidence_sources?: {
    title: string
    url: string
    source_id: string
    type: string
  }[]
}
export interface SalesDataset {
  batch: SalesDataBatch | null
  records: SalesRecord[]
  metrics: SalesMetric[]
  collection?: SalesCollection
}
export interface Review {
  expected_report_id: string
  action: 'approve' | 'reject'
  feedback: string
  edited_content?: string
}

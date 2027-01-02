import type { TaskEvent, TaskStatus } from '../types'

export const statusLabels: Record<TaskStatus, string> = {
  created: '待开始',
  queued: '排队中',
  planning: '规划中',
  collecting: '检索中',
  writing: '撰写中',
  verifying: '核验中',
  ai_review: 'AI 审查中',
  waiting_human: '待人工审核',
  publishing: '发布中',
  completed: '已完成',
  failed: '执行失败',
  cancelled: '已取消',
}
export const nodeLabels: Record<string, string> = {
  planner: '月报规划',
  researcher: '指标与证据检索',
  'analyst.section_01': '数据口径与来源撰写',
  'analyst.section_02': '当月销量概况撰写',
  'analyst.section_03': '同比环比及趋势撰写',
  'analyst.section_04': '国内销量与出口撰写',
  'analyst.section_05': '政策与产业环境撰写',
  'analyst.section_06': '解释与局限撰写',
  editor: '全局统稿',
  analyst: '月报撰写',
  verifier: '引用核验',
  reviewer: 'AI 审查',
  human_review: '人工审核',
  publisher: '报告发布',
}
export const isTerminal = (status: TaskStatus) =>
  ['completed', 'failed', 'cancelled'].includes(status)
export const isActive = (status: TaskStatus) =>
  !isTerminal(status) && status !== 'created' && status !== 'waiting_human'
export const canEditSources = (status: TaskStatus) => ['created', 'failed'].includes(status)
export function completedNodes(events: TaskEvent[]) {
  const done = new Set<string>()
  for (const event of events) {
    if (event.event_type === 'node.started' && event.node === 'analyst') {
      for (const node of ['analyst', 'verifier', 'reviewer', 'human_review', 'publisher'])
        done.delete(node)
    }
    if (event.event_type === 'node.completed' && event.node) done.add(event.node)
  }
  return done
}
export function dateTime(value: string) {
  if (!value) return '—'
  // SQLite may return naive UTC timestamps; interpret them consistently as UTC.
  const normalized = /(?:Z|[+-]\d{2}:\d{2})$/i.test(value) ? value : `${value}Z`
  const date = new Date(normalized)
  return Number.isNaN(date.getTime())
    ? '—'
    : new Intl.DateTimeFormat('zh-CN', {
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      }).format(date)
}
export function eventText(event: TaskEvent) {
  const node = nodeLabels[event.node || ''] || event.node || '工作流'
  const labels: Record<string, string> = {
    'task.created': '研究任务已创建',
    'task.cancelled': '任务已取消',
    'node.started': `${node}开始`,
    'node.completed': `${node}完成`,
    'workflow.queued': '已提交至执行队列',
    'workflow.review_queued': '审核决定已提交至执行队列',
    'workflow.retry_queued': '已提交检查点重试',
    'workflow.failed': '执行中断，可尝试从检查点重试',
    'workflow.completed': '研究完成，报告已发布',
    'workflow.waiting_human': '报告已就绪，等待人工审核',
    'workflow.paused': '报告已就绪，等待人工审核',
    'workflow.started': '研究工作流已启动',
    'workflow.updated': '工作流状态已更新',
  }
  return (
    labels[event.event_type] ||
    (event.event_type.startsWith('source.')
      ? '资料状态已更新'
      : event.event_type.startsWith('review.')
        ? '审核决定已记录'
        : event.message)
  )
}

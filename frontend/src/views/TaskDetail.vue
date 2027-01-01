<script setup lang="ts">
import { computed, ref, toRef, watch } from 'vue'
import {
  ArrowLeft,
  Play,
  RefreshCw,
  Square,
  Check,
  GitBranch,
  FileText,
  Activity,
  ShieldCheck,
  Clock3,
  ClipboardCheck,
  PencilLine,
  Eye,
  GitCompareArrows,
} from 'lucide-vue-next'
import { api } from '../api'
import type { Review } from '../types'
import { useTask } from '../composables/useTask'
import { completedNodes, dateTime, eventText, isActive, nodeLabels } from '../lib/presentation'
import StatusBadge from '../components/StatusBadge.vue'
import SourcePanel from '../components/SourcePanel.vue'
import SalesDataPanel from '../components/SalesDataPanel.vue'
import MarkdownReport from '../components/MarkdownReport.vue'
import ReportExport from '../components/ReportExport.vue'
import ReportDiff from '../components/ReportDiff.vue'

const props = defineProps<{ id: string }>()
const {
  task,
  workflow,
  sources,
  events,
  reports,
  usages,
  salesData,
  error,
  loading,
  connection,
  refresh,
} = useTask(toRef(props, 'id'))
const tab = ref('report')
const busy = ref(false)
const sourcesBusy = ref(false)
const actionError = ref('')
const notice = ref('')
const selectedVersion = ref('')
const editMode = ref(false)
const editedContent = ref('')
const feedback = ref('')
const confirm = ref<'approve' | 'reject' | 'cancel' | null>(null)
const confirmDialog = ref<HTMLDialogElement>()
const baseline = ref('')
const reviewReportId = ref('')
const pendingDraft = computed(() => editedContent.value !== baseline.value)
const staleReview = computed(
  () => !!reviewReportId.value && reviewReportId.value !== reports.value[0]?.id,
)
const canStart = computed(
  () => !task.value?.report_month || salesData.value.batch?.status === 'ready',
)
const selectedReport = computed(() =>
  reports.value.find((item) => item.id === selectedVersion.value),
)
const content = computed(
  () => selectedReport.value?.content_md ?? workflow.value?.final_report ?? '',
)
const trendChartUrl = computed(
  () => selectedReport.value?.trend_chart_url ?? reports.value[0]?.trend_chart_url ?? '',
)
const reportContent = computed(() =>
  selectedVersion.value
    ? content.value
    : workflow.value?.final_report ||
      workflow.value?.draft_markdown ||
      reports.value[0]?.content_md ||
      '',
)
const exportableReport = computed(() => {
  const report = selectedReport.value ?? (!selectedVersion.value ? reports.value[0] : undefined)
  return report?.content_md === reportContent.value ? report : undefined
})
const tokenCount = computed(() =>
  usages.value.reduce((sum, item) => sum + item.prompt_tokens + item.completion_tokens, 0),
)
const flow = [
  'planner',
  'researcher',
  'analyst',
  'verifier',
  'reviewer',
  'human_review',
  'publisher',
]
const doneNodes = computed(() => completedNodes(events.value))
const currentNode = computed(() =>
  task.value?.status === 'waiting_human' ? 'human_review' : task.value?.current_node,
)
const connectionLabel = computed(
  () =>
    ({
      connecting: '连接进度中',
      live: '实时进度已连接',
      reconnecting: '连接恢复中 · 定时刷新',
      closed: '执行已结束',
    })[connection.value],
)
watch(
  () => props.id,
  () => {
    selectedVersion.value = ''
    editMode.value = false
    editedContent.value = ''
    baseline.value = ''
    reviewReportId.value = ''
    feedback.value = ''
    confirm.value = null
    actionError.value = ''
    notice.value = ''
    sourcesBusy.value = false
  },
)
watch(
  () => [workflow.value?.draft_markdown, task.value?.status, reports.value[0]?.id] as const,
  ([draft, status, reportId]) => {
    if (
      status === 'waiting_human' &&
      draft &&
      reportId &&
      reports.value[0]?.content_md === draft &&
      !pendingDraft.value &&
      !feedback.value.trim() &&
      !confirm.value
    ) {
      baseline.value = draft
      editedContent.value = draft
      reviewReportId.value = reportId
    }
  },
  { immediate: true },
)
watch(
  confirm,
  (value) => {
    if (value) confirmDialog.value?.showModal()
    else confirmDialog.value?.close()
  },
  { flush: 'post' },
)
watch([() => task.value?.status, notice], ([status, message]) => {
  if (status === 'completed' && message === '审核决定已受理，正在发布报告。')
    notice.value = '报告已发布，可查阅、比较或下载各版本。'
})
async function perform(operation: () => Promise<unknown>, message: string) {
  if (busy.value) return
  busy.value = true
  actionError.value = ''
  notice.value = ''
  const id = props.id
  try {
    await operation()
    if (props.id === id) {
      notice.value = message
      await refresh()
    }
  } catch (reason) {
    if (props.id === id) {
      actionError.value = reason instanceof Error ? reason.message : '操作失败，请重试。'
      await refresh()
    }
  } finally {
    busy.value = false
  }
}
function requestDecision(action: 'approve' | 'reject') {
  actionError.value = ''
  if (!reviewReportId.value || staleReview.value) {
    actionError.value = '报告版本已变化，请核对最新报告后重新审核。当前输入已保留。'
    return
  }
  if (tab.value === 'diff') {
    actionError.value = '请先切回“研究报告”查看当前正文，再提交审核。'
    return
  }
  if (selectedVersion.value) {
    actionError.value = '请先切回“当前报告”再提交审核。'
    return
  }
  if (action === 'reject' && !feedback.value.trim()) {
    actionError.value = '驳回时请填写具体的修改意见。'
    return
  }
  if (action === 'approve' && pendingDraft.value && !editedContent.value.trim()) {
    actionError.value = '修改后的报告不能为空。'
    return
  }
  if (feedback.value.length > 5000 || editedContent.value.length > 200000) {
    actionError.value = '审核意见或报告正文超过允许长度。'
    return
  }
  confirm.value = action
}
async function commitDecision() {
  const action = confirm.value
  confirm.value = null
  if (action === 'cancel') {
    await perform(
      () => api.cancel(props.id),
      '任务已取消。正在进行的外部请求将在返回或超时后停止。',
    )
    return
  }
  if (action !== 'approve' && action !== 'reject') return
  const body: Review = {
    action,
    feedback: feedback.value.trim(),
    expected_report_id: reviewReportId.value,
  }
  const reviewingId = props.id
  if (action === 'approve' && pendingDraft.value) body.edited_content = editedContent.value
  await perform(
    async () => {
      await api.review(reviewingId, body)
      if (props.id === reviewingId) {
        feedback.value = ''
        editMode.value = false
        baseline.value = ''
        editedContent.value = ''
      }
    },
    action === 'approve'
      ? '审核决定已受理，正在发布报告。'
      : '修改意见已提交，系统将生成修订版本。',
  )
}
function loadLatestReview() {
  const latest = reports.value[0]
  if (!latest || latest.content_md !== workflow.value?.draft_markdown) return
  confirm.value = null
  baseline.value = latest.content_md
  editedContent.value = latest.content_md
  reviewReportId.value = latest.id
  feedback.value = ''
  editMode.value = false
  selectedVersion.value = ''
  tab.value = 'report'
  actionError.value = ''
  notice.value = '已载入最新报告，请重新核对正文并填写审核意见。'
}
function start() {
  return perform(() => api.start(props.id), '月报任务已受理，可在下方跟踪进度。')
}
function retry() {
  return perform(() => api.retry(props.id), '重试已受理，将从保存的执行状态继续。')
}
</script>

<template>
  <RouterLink to="/" class="back-link"><ArrowLeft :size="15" />返回研究任务</RouterLink>
  <div v-if="loading && !task" class="empty-state">
    <RefreshCw class="spinning" :size="24" />
    <p>正在加载任务工作台…</p>
  </div>
  <div v-if="error" class="alert error" role="alert">
    {{ error }}<button class="text-button" @click="refresh">重新加载</button>
  </div>
  <template v-if="task">
    <div class="page-heading detail-heading">
      <div>
        <div class="eyebrow">RESEARCH / {{ task.id.slice(0, 8).toUpperCase() }}</div>
        <h1>{{ task.topic }}</h1>
        <p>{{ task.research_goal || '围绕行业现状、趋势与建议开展研究。' }}</p>
        <div class="task-meta">
          <StatusBadge :status="task.status" /><span
            ><Clock3 :size="13" /> {{ dateTime(task.created_at) }} 创建</span
          ><span>{{
            task.report_month
              ? `${task.report_month} · ${task.statistical_caliber}`
              : `${task.report_length.toLocaleString()} 字 · ${task.audience}`
          }}</span>
        </div>
      </div>
      <div class="heading-actions">
        <button class="button secondary" :disabled="busy" @click="refresh">
          <RefreshCw :size="15" />刷新
        </button>
        <button
          v-if="task.status === 'created'"
          class="button primary"
          :disabled="busy || sourcesBusy || !canStart"
          @click="start"
        >
          <Play :size="15" />生成月报
        </button>
        <button
          v-if="task.status === 'failed'"
          class="button primary"
          :disabled="busy || sourcesBusy"
          @click="retry"
        >
          <RefreshCw :size="15" />从检查点重试
        </button>
        <button
          v-if="!['completed', 'cancelled'].includes(task.status)"
          class="button secondary danger-text"
          :disabled="busy"
          @click="confirm = 'cancel'"
        >
          <Square :size="13" />取消任务
        </button>
      </div>
    </div>
    <div v-if="actionError" class="alert error" role="alert">{{ actionError }}</div>
    <div v-if="task.status === 'waiting_human' && staleReview" class="alert error" role="alert">
      报告已在其他页面修订。当前编辑与意见已保留，请先核对新版再审核。
      <button class="text-button" @click="loadLatestReview">放弃当前输入并载入新版</button>
    </div>
    <div v-if="notice" class="alert success" role="status">{{ notice }}</div>
    <div v-if="task.last_error" class="alert error" role="alert">
      执行失败：{{ task.last_error }}。可尝试从检查点重试。
    </div>
    <section class="panel progress-panel">
      <div class="progress-heading">
        <h2><GitBranch :size="17" />研究流程</h2>
        <span class="connection-label" :class="connection"><i></i>{{ connectionLabel }}</span>
      </div>
      <ol class="workflow-steps">
        <li
          v-for="(node, index) in flow"
          :key="node"
          :class="{
            done: doneNodes.has(node),
            current:
              currentNode === node && !['completed', 'cancelled', 'failed'].includes(task.status),
          }"
        >
          <span class="step-circle"
            ><Check v-if="doneNodes.has(node) && currentNode !== node" :size="15" /><span v-else>{{
              String(index + 1).padStart(2, '0')
            }}</span></span
          ><span>{{ nodeLabels[node] || node }}</span>
        </li>
      </ol>
      <p v-if="isActive(task.status)" class="progress-caption">
        任务正在后台执行，你可以离开页面，之后再回来查看。
      </p>
      <p v-else-if="task.status === 'waiting_human'" class="progress-caption">
        系统已完成本轮研究，请检查正文、引用和审查意见，再提交审核决定。
      </p>
    </section>
    <SalesDataPanel
      :key="id"
      :task-id="id"
      :status="task.status"
      :report-month="task.report_month"
      :dataset="salesData"
      @changed="refresh"
      @busy="sourcesBusy = $event"
    />
    <div class="detail-layout">
      <div class="detail-main">
        <section class="panel report-panel">
          <div class="panel-toolbar">
            <div class="tabs">
              <button :class="{ selected: tab === 'report' }" @click="tab = 'report'">
                <FileText :size="15" />研究报告</button
              ><button
                :class="{ selected: tab === 'diff' }"
                :aria-pressed="tab === 'diff'"
                @click="tab = 'diff'"
              >
                <GitCompareArrows :size="15" />版本对比</button
              ><button :class="{ selected: tab === 'events' }" @click="tab = 'events'">
                <Activity :size="15" />运行记录 <span>{{ events.length }}</span></button
              ><button :class="{ selected: tab === 'metrics' }" @click="tab = 'metrics'">
                模型用量
              </button>
            </div>
            <select
              v-if="tab === 'report' && reports.length"
              v-model="selectedVersion"
              class="version-select"
              aria-label="报告版本"
            >
              <option value="">当前报告</option>
              <option v-for="report in reports" :key="report.id" :value="report.id">
                V{{ report.version }} · {{ report.status === 'published' ? '已发布' : '草稿'
                }}{{ report.created_by === 'human' ? ' · 人工编辑' : '' }}
              </option>
            </select>
          </div>
          <ReportDiff
            v-if="tab === 'diff'"
            :key="id"
            :task-id="id"
            :reports="reports"
            :initial-target-id="selectedVersion || reports[0]?.id || ''"
            :unsaved="pendingDraft"
          />
          <ReportExport
            v-if="tab === 'report' && exportableReport"
            :key="`${id}:${exportableReport.id}`"
            :task-id="id"
            :report="exportableReport"
            :unsaved="pendingDraft && !selectedVersion"
          />
          <p v-if="selectedVersion && tab === 'report'" class="alert success">
            正在查阅历史版本。侧栏核验信息对应当前研究；提交审核前请切回“当前报告”。
          </p>
          <template v-if="tab === 'report'"
            ><div v-if="reportContent" class="report-document">
              <div class="document-meta">
                <span>RESEARCH REPORT</span
                ><span
                  >{{ selectedReport ? `V${selectedReport.version}` : '当前版本' }} ·
                  {{
                    selectedReport?.status === 'published' ||
                    (!selectedVersion && task.status === 'completed')
                      ? '已发布'
                      : '研究草稿'
                  }}</span
                >
              </div>
              <a
                v-if="trendChartUrl"
                class="trend-chart-link"
                :href="trendChartUrl"
                target="_blank"
                rel="noopener noreferrer"
              >
                <img
                  class="trend-chart-image"
                  :src="trendChartUrl"
                  alt="当前报告版本的月度销量趋势图"
                  loading="lazy"
                />
                <span class="trend-chart-caption">当前已保存版本的趋势图，点击查看大图</span>
              </a>
              <MarkdownReport :content="reportContent" />
            </div>
            <div v-else class="empty-state report-empty">
              <div class="empty-icon"><FileText :size="30" /></div>
              <h3>报告将在这里呈现</h3>
              <p>
                {{
                  task.status === 'created'
                    ? '先导入销量数据并核对指标，再点击“生成月报”。'
                    : task.status === 'cancelled'
                      ? '任务已取消，尚未形成报告。'
                      : '研究进行中，正文生成后会自动更新。'
                }}
              </p>
            </div></template
          >
          <div v-if="tab === 'events'" class="event-timeline">
            <div v-for="event in [...events].reverse()" :key="event.sequence" class="timeline-item">
              <span
                class="timeline-dot"
                :class="{ failure: event.event_type.includes('failed') }"
              ></span>
              <div>
                <strong>{{ eventText(event) }}</strong
                ><small>{{ event.event_type }} · #{{ event.sequence }}</small>
              </div>
              <time>{{ dateTime(event.created_at) }}</time>
            </div>
            <p v-if="!events.length" class="small-empty">暂无运行记录。</p>
          </div>
          <div v-if="tab === 'metrics'" class="metrics-content">
            <div class="metrics-summary">
              <span
                >累计 Token<strong>{{ tokenCount.toLocaleString() }}</strong></span
              ><span
                >模型调用<strong>{{ usages.length }}</strong></span
              ><span
                >累计模型耗时<strong
                  >{{ (usages.reduce((sum, item) => sum + item.latency_ms, 0) / 1000).toFixed(1)
                  }}<small> s</small></strong
                ></span
              >
            </div>
            <p v-if="!usages.length" class="small-empty">
              暂无模型调用记录。离线演示不会产生模型 Token 用量。
            </p>
            <div v-for="usage in usages" :key="usage.id" class="usage-row">
              <strong>{{ nodeLabels[usage.node] || usage.node }}</strong
              ><span>{{ usage.model }}</span
              ><span>{{ usage.prompt_tokens }} 输入 / {{ usage.completion_tokens }} 输出</span
              ><span>{{ (usage.latency_ms / 1000).toFixed(1) }} s</span>
            </div>
            <p class="source-hint">
              用量以已记录调用为准；供应商账单与外部请求重试费用需另行核对。
            </p>
          </div>
        </section>
        <section v-if="task.status === 'waiting_human'" class="panel review-panel">
          <div class="panel-heading">
            <h2><ClipboardCheck :size="18" />人工审核</h2>
            <span class="tag amber">等待你的决定</span>
          </div>
          <p class="muted">结合正文与原始证据判断。通过后发布；驳回后根据意见生成新版本。</p>
          <div class="review-mode">
            <button
              class="button secondary compact"
              :class="{ chosen: editMode }"
              :disabled="busy"
              @click="editMode = !editMode"
            >
              <component :is="editMode ? Eye : PencilLine" :size="14" />{{
                editMode ? '收起正文编辑' : '编辑后通过'
              }}</button
            ><span v-if="pendingDraft" class="muted small"
              >有未提交的正文修改；提交通过时将保存</span
            >
          </div>
          <label v-if="editMode" class="field"
            >报告正文（Markdown）<textarea
              v-model="editedContent"
              class="markdown-editor"
              rows="16"
              maxlength="200000"
              :disabled="busy"
            ></textarea></label
          ><label class="field"
            >审核意见 <span class="muted">（驳回时必填）</span
            ><textarea
              v-model="feedback"
              rows="3"
              maxlength="5000"
              :disabled="busy"
              placeholder="例如：请补充竞争格局分析，并标明数据对应的时间范围。"
            ></textarea>
          </label>
          <div class="review-actions">
            <button class="button secondary" :disabled="busy" @click="requestDecision('reject')">
              驳回并修订</button
            ><button class="button primary" :disabled="busy" @click="requestDecision('approve')">
              <Check :size="16" />通过并发布
            </button>
          </div>
        </section>
      </div>
      <aside class="detail-aside">
        <SourcePanel
          :key="id"
          :task-id="id"
          :status="task.status"
          :sources="sources"
          @changed="refresh"
          @busy="sourcesBusy = $event"
        />
        <section class="panel verification-panel">
          <div class="panel-heading">
            <h2><ShieldCheck :size="17" />质量与引用</h2>
          </div>
          <p v-if="tab === 'diff'" class="source-hint">
            侧栏证据与质量信息对应当前研究，不随对比版本切换。
          </p>
          <div class="quality-row">
            <span>证据条目</span><strong>{{ workflow?.evidence_items.length || 0 }}</strong>
          </div>
          <div class="quality-row">
            <span>引用覆盖率</span
            ><strong>{{
              workflow?.citation_review.citation_coverage !== undefined
                ? `${Math.round(workflow.citation_review.citation_coverage * 100)}%`
                : '待核验'
            }}</strong>
          </div>
          <div class="quality-row">
            <span>修订次数</span><strong>{{ task.revision_count }}</strong>
          </div>
          <p v-if="workflow?.ai_review.comments" class="review-comment">
            {{ workflow.ai_review.comments }}
          </p>
          <ul v-if="workflow?.ai_review.issues?.length" class="review-issues">
            <li v-for="issue in workflow.ai_review.issues" :key="issue" class="quality-warning">
              {{ issue }}
            </li>
          </ul>
          <p
            v-for="warning in workflow?.citation_review.warnings || []"
            :key="warning"
            class="quality-warning"
          >
            {{ warning }}
          </p>
          <details v-if="workflow?.evidence_items.length" class="evidence-details">
            <summary>查看引用对应证据</summary>
            <div v-for="item in workflow.evidence_items" :key="item.chunk_id" class="evidence-card">
              <strong>[{{ item.citation_id }}] {{ item.source_title }}</strong
              ><small
                >分块 {{ item.ordinal
                }}{{ item.page_no != null ? ` · 第 ${item.page_no} 页` : '' }}</small
              >
              <p>{{ item.quote }}</p>
            </div>
          </details>
          <p class="source-hint">引用核验检查编号与证据对应关系，事实准确性仍需人工确认。</p>
        </section>
        <section v-if="workflow?.outline.length" class="panel outline-panel">
          <div class="panel-heading"><h2>研究提纲</h2></div>
          <ol>
            <li v-for="section in workflow.outline" :key="section.title">{{ section.title }}</li>
          </ol>
        </section>
      </aside>
    </div>
  </template>
  <dialog
    ref="confirmDialog"
    class="confirm-dialog"
    aria-labelledby="confirm-title"
    @cancel.prevent="confirm = null"
  >
    <div class="dialog-header">
      <h2 id="confirm-title">
        {{
          confirm === 'cancel'
            ? '确认取消任务？'
            : confirm === 'reject'
              ? '确认驳回并修订？'
              : '确认通过并发布？'
        }}
      </h2>
    </div>
    <p>
      {{
        confirm === 'cancel'
          ? '任务取消后无法继续；已经发出的外部请求需等待返回或超时。'
          : confirm === 'reject'
            ? '系统将依据你的审核意见重新撰写报告，已有版本会保留。未通过的正文编辑不会提交。'
            : '请确认已核对报告内容与引用。通过后当前报告将发布。'
      }}
    </p>
    <div class="review-actions">
      <button class="button secondary" @click="confirm = null">返回检查</button
      ><button class="button primary" @click="commitDecision">
        确认{{ confirm === 'cancel' ? '取消' : confirm === 'reject' ? '驳回' : '发布' }}
      </button>
    </div>
  </dialog>
</template>

<style scoped>
.trend-chart-link {
  display: block;
  margin: 14px 0 20px;
  border: 1px solid var(--border);
  border-radius: 6px;
  overflow: hidden;
  background: #f8faf9;
}
.trend-chart-image {
  display: block;
  width: 100%;
  max-height: 480px;
  object-fit: contain;
}
.trend-chart-caption {
  display: block;
  padding: 8px 12px;
  color: var(--muted);
  font-size: 11px;
  text-align: center;
}
</style>

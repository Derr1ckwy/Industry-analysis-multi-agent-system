<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { GitCompareArrows, LoaderCircle, RefreshCw } from 'lucide-vue-next'
import { api } from '../api'
import { dateTime } from '../lib/presentation'
import type { Report, ReportDiff, ReportVersionSummary } from '../types'

const props = defineProps<{
  taskId: string
  reports: Report[]
  initialTargetId: string
  unsaved: boolean
}>()
const targetId = ref('')
const baseId = ref('')
const context = ref(3)
const loading = ref(false)
const error = ref('')
const result = ref<ReportDiff | null>(null)
const versions = computed(() => [...props.reports].sort((a, b) => b.version - a.version))
const target = computed(() => versions.value.find((report) => report.id === targetId.value))
const earlier = computed(() =>
  versions.value.filter((report) => report.version < (target.value?.version ?? 0)),
)
const base = computed(() => earlier.value.find((report) => report.id === baseId.value))
let controller: AbortController | undefined
let generation = 0
let disposed = false

function label(report: ReportVersionSummary) {
  return `V${report.version} · ${report.status === 'published' ? '已发布' : '草稿'} · ${report.created_by === 'human' ? '人工编辑' : '系统生成'}`
}
watch(
  [() => props.initialTargetId, () => versions.value.map((report) => report.id).join(',')],
  ([initial]) => {
    // Polling may add a version. Keep the pair the reader is inspecting stable.
    if (!versions.value.some((report) => report.id === targetId.value)) {
      targetId.value =
        versions.value.find((report) => report.id === initial)?.id ?? versions.value[0]?.id ?? ''
    }
  },
  { immediate: true },
)
watch(
  targetId,
  () => {
    baseId.value = earlier.value[0]?.id ?? ''
  },
  { immediate: true },
)
watch(
  () => earlier.value.map((report) => report.id).join(','),
  () => {
    if (!earlier.value.some((report) => report.id === baseId.value))
      baseId.value = earlier.value[0]?.id ?? ''
  },
)

async function load() {
  controller?.abort()
  const current = ++generation
  result.value = null
  error.value = ''
  loading.value = false
  if (disposed || !target.value || !base.value) return
  controller = new AbortController()
  const signal = controller.signal
  loading.value = true
  try {
    const comparison = await api.reportDiff(
      props.taskId,
      targetId.value,
      baseId.value,
      context.value,
      signal,
    )
    if (current === generation && !disposed && !signal.aborted) result.value = comparison
  } catch (reason) {
    if (current === generation && !disposed && !signal.aborted)
      error.value = reason instanceof Error ? reason.message : '版本对比失败，请重试。'
  } finally {
    if (current === generation && !disposed) loading.value = false
  }
}
watch(
  [
    () => props.taskId,
    targetId,
    baseId,
    context,
    () => target.value?.status,
    () => base.value?.status,
  ],
  load,
  { immediate: true, flush: 'post' },
)
onBeforeUnmount(() => {
  disposed = true
  generation++
  controller?.abort()
})
</script>

<template>
  <section class="report-diff" aria-label="报告版本对比" :aria-busy="loading">
    <div class="comparison-heading">
      <h2><GitCompareArrows :size="18" />版本对比</h2>
      <p class="muted">查看已保存正文的逐行变化。新增以 + 标记，删除以 − 标记。</p>
    </div>
    <p v-if="unsaved" class="comparison-note">
      当前有未提交的正文编辑，不参与版本对比。提交审核后可比较保存的结果。
    </p>
    <div v-if="versions.length" class="comparison-controls">
      <label class="field"
        >目标版本<select v-model="targetId" aria-label="对比目标版本">
          <option v-for="report in versions" :key="report.id" :value="report.id">
            {{ label(report) }}
          </option>
        </select></label
      >
      <label class="field"
        >基准版本<select v-model="baseId" aria-label="对比基准版本" :disabled="!earlier.length">
          <option v-if="!earlier.length" value="">没有更早版本</option>
          <option v-for="report in earlier" :key="report.id" :value="report.id">
            {{ label(report) }}
          </option>
        </select></label
      >
      <label class="field context-select"
        >上下文<select v-model.number="context" aria-label="差异上下文行数">
          <option :value="0">仅变化</option>
          <option :value="3">前后 3 行</option>
          <option :value="5">前后 5 行</option>
        </select></label
      >
    </div>
    <p v-if="!versions.length" class="small-empty">
      还没有已保存的报告。生成报告与修订版本后可在这里对比。
    </p>
    <p v-else-if="!earlier.length" class="small-empty">
      这是最早的报告版本，没有上一版可对比。生成修订版本后再来查看。
    </p>
    <p v-else-if="loading" class="comparison-loading" role="status">
      <LoaderCircle class="spinning" :size="17" />正在比较已保存版本…
    </p>
    <div v-else-if="error" class="alert error" role="alert">
      {{ error }}<button class="text-button" @click="load"><RefreshCw :size="13" />重试对比</button>
    </div>
    <template v-else-if="result?.base">
      <div class="comparison-summary" role="status">
        <strong>V{{ result.base.version }} → V{{ result.target.version }}</strong>
        <span class="added-count">+ 新增 {{ result.added_lines }} 行</span
        ><span class="removed-count">− 删除 {{ result.removed_lines }} 行</span>
        <span class="muted">保留 {{ result.unchanged_lines }} 行</span>
      </div>
      <p class="comparison-dates muted">
        基准：{{ dateTime(result.base.created_at) }} · 目标：{{
          dateTime(result.target.created_at)
        }}
      </p>
      <p v-if="!result.has_changes" class="comparison-empty">
        两个版本的正文相同。版本来源、发布状态或审核记录可能不同。
      </p>
      <p
        v-if="result.base_ends_with_newline !== result.target_ends_with_newline"
        class="comparison-note"
      >
        文件末尾换行已{{ result.target_ends_with_newline ? '增加' : '移除' }}。
      </p>
      <p v-if="result.hunks.length" class="muted small">
        以下为 Markdown 原文；未变化的长段落已省略。行数按当前对齐结果计算，空白也参与比较。
      </p>
      <div
        v-if="result.hunks.length"
        class="diff-scroll"
        tabindex="0"
        aria-label="版本正文差异，可滚动查看"
      >
        <section v-for="(hunk, index) in result.hunks" :key="index" class="diff-hunk">
          <h3>
            变更区段 {{ index + 1 }} · 旧版 {{ hunk.old_start }} 起 {{ hunk.old_count }} 行 → 新版
            {{ hunk.new_start }} 起 {{ hunk.new_count }} 行
          </h3>
          <table class="diff-table">
            <caption class="sr-only">
              变更区段
              {{
                index + 1
              }}
              的逐行对比
            </caption>
            <colgroup>
              <col class="line-number-column" />
              <col class="line-number-column" />
              <col class="kind-column" />
              <col />
            </colgroup>
            <thead>
              <tr>
                <th scope="col">旧行</th>
                <th scope="col">新行</th>
                <th scope="col"><span class="sr-only">变更</span></th>
                <th scope="col">Markdown 原文</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(line, row) in hunk.lines"
                :key="row"
                :class="line.kind"
                :data-kind="line.kind"
              >
                <td class="line-number">{{ line.old_line ?? '' }}</td>
                <td class="line-number">{{ line.new_line ?? '' }}</td>
                <td class="diff-kind">
                  <span aria-hidden="true">{{
                    line.kind === 'added' ? '+' : line.kind === 'removed' ? '−' : ' '
                  }}</span
                  ><span class="sr-only">{{
                    line.kind === 'added' ? '新增' : line.kind === 'removed' ? '删除' : '未变化'
                  }}</span>
                </td>
                <td class="line-content">{{ line.text || '\u00a0' }}</td>
              </tr>
            </tbody>
          </table>
        </section>
      </div>
    </template>
    <p class="source-hint">
      对比仅展示正文修改，不判断修改是否正确，也不比较证据和审核记录。返回“研究报告”可查阅或下载对应版本。
    </p>
  </section>
</template>

<style scoped>
.report-diff {
  padding: 24px;
  min-width: 0;
}
.comparison-heading h2 {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  font-size: 16px;
}
.comparison-heading p {
  margin: 8px 0 18px;
}
.comparison-controls {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 18px;
}
.comparison-controls .field {
  flex: 1 1 180px;
  min-width: 0;
  margin: 0;
}
.comparison-controls .context-select {
  flex: 0 1 125px;
}
.comparison-controls select {
  width: 100%;
  min-width: 0;
}
.comparison-note {
  background: #f7f7ef;
  color: #626843;
  padding: 10px 12px;
  border-radius: 4px;
}
.comparison-loading {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 24px 0;
}
.comparison-summary {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.added-count {
  color: #21623f;
}
.removed-count {
  color: #a43e34;
}
.comparison-dates {
  font-size: 11px;
  margin: 8px 0 16px;
}
.comparison-empty {
  padding: 18px 0;
}
.diff-scroll {
  max-height: 680px;
  overflow: auto;
  border: 1px solid var(--border);
  border-radius: 5px;
}
.diff-hunk h3 {
  margin: 0;
  padding: 10px 12px;
  font-size: 11px;
  color: #5e6f68;
  background: #edf2ef;
  overflow-wrap: anywhere;
}
.diff-table {
  border-collapse: collapse;
  table-layout: fixed;
  width: 100%;
  font-size: 12px;
}
.line-number-column {
  width: 3.3em;
}
.kind-column {
  width: 1.8em;
}
.diff-table th {
  font-size: 10px;
  font-weight: 500;
  color: #66756c;
  padding: 5px 2px;
  background: #f7f9f7;
}
.diff-table th:last-child {
  text-align: left;
  padding-left: 8px;
}
.diff-table td {
  vertical-align: top;
  border-bottom: 1px solid #eef1ed;
}
.line-number,
.diff-kind {
  padding: 4px 2px;
  text-align: center;
  color: #6a766d;
  user-select: none;
  font-family: Consolas, monospace;
  font-size: 10px;
}
.line-content {
  padding: 4px 8px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  tab-size: 4;
  font-family: Consolas, 'Microsoft YaHei', monospace;
}
.added {
  background: #ecf7ed;
}
.removed {
  background: #fff0ed;
}
.added .diff-kind {
  color: #21623f;
  font-weight: 700;
}
.removed .diff-kind {
  color: #a43e34;
  font-weight: 700;
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}
@media (max-width: 700px) {
  .report-diff {
    padding: 18px 14px;
  }
  .comparison-controls .field {
    flex-basis: 100%;
  }
  .comparison-controls .context-select {
    flex: 1 1 100%;
  }
  .diff-table {
    font-size: 11px;
  }
}
</style>

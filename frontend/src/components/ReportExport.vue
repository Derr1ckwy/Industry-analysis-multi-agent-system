<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { Download, LoaderCircle } from 'lucide-vue-next'
import { api } from '../api'
import type { Report } from '../types'

const props = defineProps<{ taskId: string; report: Report; unsaved: boolean }>()
const busy = ref(false)
const error = ref('')
const notice = ref('')
let controller: AbortController | undefined
onBeforeUnmount(() => controller?.abort())

async function download(format: 'md' | 'docx') {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  const taskId = props.taskId
  const reportId = props.report.id
  controller = new AbortController()
  const signal = controller.signal
  try {
    const artifact = await api.exportReport(taskId, reportId, format, signal)
    const blob = await api.downloadReport(taskId, reportId, artifact.id, signal)
    if (signal.aborted) return
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = artifact.filename
    document.body.append(anchor)
    anchor.click()
    anchor.remove()
    // Let the browser consume the object URL before revoking it.
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    notice.value = `V${artifact.version} ${artifact.report_status === 'published' ? '已发布报告' : '草稿'}已准备下载。`
  } catch (reason) {
    if (!signal.aborted)
      error.value = reason instanceof Error ? reason.message : '导出失败，请重试。'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="report-export" :aria-busy="busy">
    <div class="export-actions">
      <span class="muted small"
        >导出 V{{ report.version }} · {{ report.status === 'published' ? '已发布' : '草稿' }}</span
      >
      <button class="button secondary compact" :disabled="busy" @click="download('md')">
        <LoaderCircle v-if="busy" class="spinning" :size="14" /><Download v-else :size="14" />下载
        Markdown
      </button>
      <button class="button secondary compact" :disabled="busy" @click="download('docx')">
        <Download :size="14" />下载 DOCX
      </button>
    </div>
    <p v-if="unsaved" class="muted small">
      当前有未提交修改，下载内容为已保存版本。请提交审核后再导出修改后的正文。
    </p>
    <p v-if="error" class="alert error" role="alert">{{ error }}</p>
    <p v-if="notice" class="muted small" role="status">{{ notice }}</p>
  </div>
</template>

<style scoped>
.report-export {
  padding: 12px 24px;
  border-bottom: 1px solid var(--border);
}
.export-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.report-export p {
  margin: 8px 0 0;
}
</style>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { FileText, Link2, Upload, ExternalLink, X, ChevronRight, RefreshCw } from 'lucide-vue-next'
import { api } from '../api'
import type { Source, SourceChunk, TaskStatus } from '../types'
import { canEditSources } from '../lib/presentation'
const props = defineProps<{ taskId: string; status: TaskStatus; sources: Source[] }>()
const emit = defineEmits<{ changed: []; busy: [value: boolean] }>()
const url = ref('')
const busy = ref(false)
const error = ref('')
const notice = ref('')
const inspected = ref<Source | null>(null)
const chunks = ref<SourceChunk[]>([])
const chunkLoading = ref(false)
const chunkError = ref('')
const mutable = computed(() => canEditSources(props.status))
watch(busy, (value) => emit('busy', value), { flush: 'sync' })
let viewGeneration = 0
watch(
  () => props.taskId,
  () => {
    viewGeneration++
    inspected.value = null
    chunks.value = []
    error.value = ''
    notice.value = ''
    url.value = ''
  },
)
async function perform(operation: () => Promise<unknown>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    await operation()
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '资料操作失败。'
  } finally {
    busy.value = false
    emit('changed')
  }
}
async function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  if (!/\.(pdf|txt)$/i.test(file.name)) {
    error.value = '请选择 PDF 或 UTF-8 TXT 文件。'
    input.value = ''
    return
  }
  if (file.size > 20 * 1024 * 1024) {
    error.value = '文件不能超过 20 MiB。'
    input.value = ''
    return
  }
  await perform(() => api.upload(props.taskId, file))
  input.value = ''
}
async function addUrl() {
  const value = url.value.trim()
  if (!/^https?:\/\//i.test(value)) {
    error.value = '请输入完整的 HTTP/HTTPS 网页地址。'
    return
  }
  await perform(async () => {
    await api.addUrl(props.taskId, value)
    url.value = ''
  })
}
async function inspect(source: Source) {
  const generation = ++viewGeneration
  inspected.value = source
  chunks.value = []
  chunkError.value = ''
  chunkLoading.value = true
  try {
    const result = await api.chunks(props.taskId, source.id)
    if (generation === viewGeneration) chunks.value = result
  } catch (reason) {
    if (generation === viewGeneration)
      chunkError.value = reason instanceof Error ? reason.message : '证据加载失败。'
  } finally {
    if (generation === viewGeneration) chunkLoading.value = false
  }
}
function processSource(sourceId: string) {
  return perform(() => api.process(props.taskId, sourceId))
}
function reindex() {
  return perform(async () => {
    const result = await api.reindexSources(props.taskId)
    notice.value = result.message
  })
}
function closeChunks() {
  viewGeneration++
  inspected.value = null
}
</script>

<template>
  <section class="panel source-panel">
    <div class="panel-heading">
      <h2>
        解释性资料 <span class="count-chip">{{ sources.length }}</span>
      </h2>
      <span class="muted small">PDF / TXT / 网页</span>
    </div>
    <div v-if="error" class="alert error" role="alert">{{ error }}</div>
    <div v-if="notice" class="alert success" role="status">{{ notice }}</div>
    <div v-if="mutable" class="source-inputs">
      <label class="upload-zone" :class="{ disabled: busy }"
        ><Upload :size="22" /><strong>{{ busy ? '资料处理中…' : '上传本地资料' }}</strong
        ><span>PDF 或 UTF-8 TXT，单文件不超过 20 MiB</span
        ><input
          type="file"
          accept=".pdf,.txt"
          :disabled="busy"
          aria-label="上传解释性资料"
          @change="upload"
      /></label>
      <form class="url-input" @submit.prevent="addUrl">
        <Link2 :size="16" /><input
          v-model="url"
          type="url"
          required
          :disabled="busy"
          aria-label="网页资料地址"
          placeholder="粘贴公开网页链接"
        /><button class="button subtle compact" :disabled="busy || !url.trim()">添加</button>
      </form>
      <p class="source-hint">网页添加后需点击“抓取正文”，仅已就绪资料会参与研究。</p>
      <button class="button subtle compact" :disabled="busy" @click="reindex">
        <RefreshCw :size="13" />重建语义索引
      </button>
    </div>
    <p v-else class="source-hint source-locked">资料已锁定，当前阶段可以查阅来源与证据分块。</p>
    <div v-if="!sources.length" class="small-empty">
      尚无解释性资料。没有资料时生成的报告仅供流程演示。
    </div>
    <ul v-else class="source-list">
      <li v-for="source in sources" :key="source.id">
        <div class="source-row">
          <span class="source-icon"
            ><component :is="source.source_type === 'url' ? Link2 : FileText" :size="18"
          /></span>
          <div class="source-info">
            <strong>{{ source.title || source.original_filename || '未命名资料' }}</strong
            ><small>{{
              source.processing_status === 'ready'
                ? `${source.chunk_count} 个证据分块`
                : { pending: '等待抓取', processing: '解析中', failed: '处理失败' }[
                    source.processing_status
                  ]
            }}</small>
          </div>
          <span class="source-state" :class="source.processing_status">{{
            { ready: '已就绪', pending: '待处理', processing: '处理中', failed: '失败' }[
              source.processing_status
            ]
          }}</span>
        </div>
        <div class="source-actions">
          <a
            v-if="source.url && /^https?:\/\//i.test(source.url)"
            :href="source.url"
            target="_blank"
            rel="noopener noreferrer"
            >查看原文 <ExternalLink :size="12" /></a
          ><button
            v-if="
              source.source_type === 'url' &&
              ['pending', 'failed'].includes(source.processing_status) &&
              mutable
            "
            :disabled="busy"
            class="text-button"
            @click="processSource(source.id)"
          >
            {{ source.processing_status === 'failed' ? '重新抓取' : '抓取正文' }}</button
          ><button v-if="source.chunk_count" class="text-button" @click="inspect(source)">
            查看证据 <ChevronRight :size="13" />
          </button>
        </div>
      </li>
    </ul>
    <div v-if="inspected" class="chunk-view">
      <div class="panel-heading">
        <h3>{{ inspected.title }} · 证据分块</h3>
        <button class="icon-button" aria-label="关闭证据分块" @click="closeChunks">
          <X :size="17" />
        </button>
      </div>
      <p v-if="chunkLoading" class="muted">加载中…</p>
      <p v-else-if="chunkError" class="alert error" role="alert">{{ chunkError }}</p>
      <div v-for="chunk in chunks" :key="chunk.id" class="chunk-item">
        <small
          >分块 {{ chunk.ordinal
          }}{{ chunk.page_no !== null ? ` · 第 ${chunk.page_no} 页` : '' }}</small
        >
        <p>{{ chunk.content }}</p>
      </div>
    </div>
  </section>
</template>

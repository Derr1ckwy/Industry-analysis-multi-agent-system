<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  ArrowRight,
  ArrowUpRight,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  Files,
  Plus,
  RefreshCw,
  Search,
  Workflow,
} from 'lucide-vue-next'
import { api } from '../api'
import type { Task, TaskStatus } from '../types'
import { dateTime, isActive, statusLabels } from '../lib/presentation'
import StatusBadge from '../components/StatusBadge.vue'
import CreateTaskDialog from '../components/CreateTaskDialog.vue'

const router = useRouter()
const tasks = ref<Task[]>([])
const total = ref(0)
const loading = ref(true)
const error = ref('')
const filter = ref('')
const query = ref('')
const page = ref(0)
const createOpen = ref(false)
const pageSize = 12
let controller: AbortController | undefined
let requestVersion = 0
let disposed = false
const filteredTasks = computed(() =>
  tasks.value.filter((task) => task.topic.toLowerCase().includes(query.value.toLowerCase())),
)
const stats = computed(() => [
  {
    label: '本页销量任务',
    value: tasks.value.length.toString().padStart(2, '0'),
    icon: Files,
    note: `筛选结果共 ${total.value} 项`,
  },
  {
    label: '本页正在进行',
    value: tasks.value
      .filter((task) => isActive(task.status))
      .length.toString()
      .padStart(2, '0'),
    icon: Workflow,
    note: '销量分析流程执行中',
  },
  {
    label: '本页待人工审核',
    value: tasks.value
      .filter((task) => task.status === 'waiting_human')
      .length.toString()
      .padStart(2, '0'),
    icon: ClipboardCheck,
    note: '需要你的专业判断',
  },
  {
    label: '本页已完成研究',
    value: tasks.value
      .filter((task) => task.status === 'completed')
      .length.toString()
      .padStart(2, '0'),
    icon: CheckCheck,
    note: '数据、指标与报告均已保留',
  },
])
async function load(quiet = false) {
  const version = ++requestVersion
  controller?.abort()
  controller = new AbortController()
  if (!quiet) loading.value = true
  try {
    const params = new URLSearchParams({
      limit: String(pageSize),
      offset: String(page.value * pageSize),
    })
    if (filter.value) params.set('status', filter.value)
    const result = await api.list(params.toString(), controller.signal)
    if (version !== requestVersion || disposed) return
    tasks.value = result.items
    total.value = result.total
    error.value = ''
  } catch (reason) {
    if (
      version === requestVersion &&
      !disposed &&
      !(reason instanceof Error && reason.name === 'AbortError')
    )
      error.value = reason instanceof Error ? reason.message : '任务列表加载失败。'
  } finally {
    if (version === requestVersion && !disposed) loading.value = false
  }
}
watch(filter, () => {
  if (page.value) page.value = 0
  else void load()
})
watch(page, () => void load())
void load()
const poll = setInterval(() => {
  if (!document.hidden && !loading.value) void load(true)
}, 10000)
onBeforeUnmount(() => {
  disposed = true
  controller?.abort()
  clearInterval(poll)
})
function created(id: string) {
  createOpen.value = false
  void router.push(`/tasks/${id}`)
}
</script>

<template>
  <div class="page-heading">
    <div>
      <div class="eyebrow">RESEARCH WORKSPACE</div>
      <h1>销量任务</h1>
      <p>把核验后的销量数据，转化为可复查的月度分析报告。</p>
    </div>
    <button class="button primary" @click="createOpen = true"><Plus :size="17" />新建分析</button>
  </div>
  <section class="welcome-banner">
    <div>
      <span class="banner-tag"><span></span> 让每项销量结论可复查</span>
      <h2>从一组核验数据，<br />到一份可信的月报。</h2>
      <p>数据校验、指标计算、证据引用与人工复核，在同一工作台完成。</p>
      <button class="text-button" @click="createOpen = true">
        开启新的研究 <ArrowRight :size="16" />
      </button>
    </div>
    <div class="banner-graphic" aria-hidden="true">
      <div class="orbit orbit-one"></div>
      <div class="orbit orbit-two"></div>
      <div class="graphic-page">
        <span>RESEARCH NOTES</span><i></i><i></i><i></i
        ><b><span></span><span></span><span></span><span></span><span></span></b><i></i>
      </div>
      <div class="graphic-chip"><CheckCheck :size="17" /> 证据可追溯</div>
      <div class="graphic-dot dot-one"></div>
      <div class="graphic-dot dot-two"></div>
    </div>
  </section>
  <section class="stats-grid" aria-label="当前页任务统计">
    <div v-for="stat in stats" :key="stat.label" class="stat-card">
      <div class="stat-top">
        <span>{{ stat.label }}</span
        ><component :is="stat.icon" :size="18" />
      </div>
      <strong>{{ stat.value }}</strong
      ><small>{{ stat.note }}</small>
    </div>
  </section>
  <section class="panel task-panel">
    <div class="panel-toolbar">
      <div class="tabs">
        <button :class="{ selected: !filter }" @click="filter = ''">
          全部任务<span v-if="!filter">{{ total }}</span></button
        ><button
          :class="{ selected: filter === 'waiting_human' }"
          @click="filter = 'waiting_human'"
        >
          待审核</button
        ><button :class="{ selected: filter === 'completed' }" @click="filter = 'completed'">
          已完成
        </button>
      </div>
      <div class="toolbar-right">
        <div class="search-input">
          <Search :size="16" /><input
            v-model="query"
            aria-label="搜索本页任务"
            placeholder="搜索本页任务…"
          />
        </div>
        <select v-model="filter" class="filter-select" aria-label="任务状态筛选">
          <option value="">所有状态</option>
          <option
            v-for="(label, status) in statusLabels"
            :key="status"
            :value="status as TaskStatus"
          >
            {{ label }}
          </option></select
        ><button class="icon-button" aria-label="刷新任务" :disabled="loading" @click="load()">
          <RefreshCw :size="16" :class="{ spinning: loading }" />
        </button>
      </div>
    </div>
    <div v-if="error" class="alert error" role="alert">
      {{ error }}<button class="text-button" @click="load()">重新加载</button>
    </div>
    <div v-if="loading && !tasks.length" class="empty-state">
      <RefreshCw class="spinning" :size="24" />
      <p>正在加载销量任务…</p>
    </div>
    <div v-else-if="!filteredTasks.length && !error" class="empty-state">
      <div class="empty-icon"><Files :size="28" /></div>
      <h3>{{ query || filter ? '没有匹配的销量任务' : '你的下一项研究，从这里开始' }}</h3>
      <p>
        {{
          query
            ? '搜索仅作用于当前页，可清空搜索或翻页查找。'
            : filter
              ? '试试其他状态，或创建一项新的研究。'
              : '创建任务并导入资料，系统将帮助你规划、撰写与核验。'
        }}
      </p>
      <button v-if="!filter && !query" class="button primary" @click="createOpen = true">
        <Plus :size="16" />创建第一项研究
      </button>
    </div>
    <div v-else-if="filteredTasks.length" class="table-scroll">
      <table class="task-table">
        <thead>
          <tr>
            <th>报告月份 / 主题</th>
            <th>任务状态</th>
            <th>报告设置</th>
            <th>最近更新</th>
            <th><span class="sr-only">操作</span></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="task in filteredTasks" :key="task.id">
            <td>
              <RouterLink :to="`/tasks/${task.id}`" class="task-title"
                ><span class="task-file-icon"><Files :size="18" /></span>
                <div>
                  <strong>{{ task.topic }}</strong
                  ><small>{{ task.research_goal || '尚未填写研究目标' }}</small>
                </div></RouterLink
              >
            </td>
            <td><StatusBadge :status="task.status" /></td>
            <td class="muted">
              {{ task.report_month || `${task.report_length.toLocaleString()} 字` }}
              <span class="subline"
                >{{
                  task.report_month
                    ? task.statistical_caliber
                    : task.language === 'zh-CN'
                      ? '中文报告'
                      : '英文报告'
                }}
                · 修订 {{ task.revision_count }} 次</span
              >
            </td>
            <td class="muted mono-small">{{ dateTime(task.updated_at) }}</td>
            <td>
              <RouterLink
                :to="`/tasks/${task.id}`"
                class="row-link"
                :aria-label="`打开${task.topic}`"
                ><ArrowUpRight :size="19"
              /></RouterLink>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="table-footer">
      <span
        >每页 {{ pageSize }} 项 · 共 {{ total }} 项{{ query ? ' · 搜索范围：当前页' : '' }}</span
      >
      <div class="pagination">
        <button
          class="icon-button"
          :disabled="page === 0 || loading"
          aria-label="上一页"
          @click="page--"
        >
          <ChevronLeft :size="17" /></button
        ><span>{{ page + 1 }} / {{ Math.max(1, Math.ceil(total / pageSize)) }}</span
        ><button
          class="icon-button"
          :disabled="(page + 1) * pageSize >= total || loading"
          aria-label="下一页"
          @click="page++"
        >
          <ChevronRight :size="17" />
        </button>
      </div>
    </div>
  </section>
  <div class="workspace-hint">
    <span class="hint-line"></span><span>可信的月报，始于明确口径与核验数据，成于逐项复查。</span
    ><span class="hint-line"></span>
  </div>
  <CreateTaskDialog :open="createOpen" @close="createOpen = false" @created="created" />
</template>

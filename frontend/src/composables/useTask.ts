import { onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'
import { api } from '../api'
import { openTaskStream } from '../lib/eventStream'
import { isTerminal } from '../lib/presentation'
import type { Report, SalesDataset, Source, Task, TaskEvent, Usage, Workflow } from '../types'

export function useTask(id: Ref<string>) {
  const task = ref<Task | null>(null)
  const workflow = ref<Workflow | null>(null)
  const sources = ref<Source[]>([])
  const events = ref<TaskEvent[]>([])
  const reports = ref<Report[]>([])
  const usages = ref<Usage[]>([])
  const salesData = ref<SalesDataset>({ batch: null, records: [], metrics: [] })
  const error = ref('')
  const loading = ref(true)
  const connection = ref('connecting')
  let controller: AbortController | null = null
  let disconnect: (() => void) | undefined
  let timer: ReturnType<typeof setTimeout> | undefined
  let poll: ReturnType<typeof setInterval> | undefined
  let fetching = false
  let refreshAgain = false
  let generation = 0
  let disposed = false
  let streamTask: string | null = null

  async function refresh() {
    if (disposed) return
    if (fetching) {
      refreshAgain = true
      return
    }
    fetching = true
    const currentGeneration = generation
    const currentId = id.value
    controller = new AbortController()
    const signal = controller.signal
    try {
      const [
        nextTask,
        nextWorkflow,
        nextSources,
        nextEvents,
        nextReports,
        nextUsages,
        nextSalesData,
      ] = await Promise.all([
        api.task(currentId, signal),
        api.workflow(currentId, signal),
        api.sources(currentId, signal),
        api.events(currentId, signal),
        api.reports(currentId, signal),
        api.usages(currentId, signal),
        api.salesData(currentId, signal),
      ])
      if (currentGeneration !== generation) return
      task.value = nextTask
      workflow.value = nextWorkflow
      sources.value = nextSources
      // A stream frame may arrive while the snapshot is in flight.
      const merged = new Map(
        [...nextEvents, ...events.value].map((event) => [event.sequence, event]),
      )
      events.value = [...merged.values()].sort((a, b) => a.sequence - b.sequence)
      reports.value = nextReports
      usages.value = nextUsages
      salesData.value = nextSalesData
      error.value = ''
      if (isTerminal(nextTask.status)) {
        disconnect?.()
        disconnect = undefined
        streamTask = null
        connection.value = 'closed'
      } else if (streamTask !== currentId) {
        disconnect?.()
        streamTask = currentId
        disconnect = openTaskStream(currentId, events.value.at(-1)?.sequence || 0, {
          onState: (state) => {
            if (currentGeneration === generation) connection.value = state
          },
          onEvent: (event) => {
            if (currentGeneration !== generation) return
            if (!events.value.some((item) => item.sequence === event.sequence))
              events.value.push(event)
            clearTimeout(timer)
            timer = setTimeout(() => void refresh(), 120)
          },
        })
      }
    } catch (reason) {
      if (
        currentGeneration === generation &&
        !(reason instanceof Error && reason.name === 'AbortError')
      )
        error.value = reason instanceof Error ? reason.message : '任务加载失败，请重试。'
    } finally {
      if (currentGeneration === generation) loading.value = false
      fetching = false
      if (refreshAgain && !disposed) {
        refreshAgain = false
        void refresh()
      }
    }
  }

  function stop() {
    generation++
    controller?.abort()
    disconnect?.()
    disconnect = undefined
    streamTask = null
    clearTimeout(timer)
    clearInterval(poll)
  }
  function resume() {
    if (!document.hidden) void refresh()
  }
  onMounted(() => {
    window.addEventListener('online', resume)
    window.addEventListener('focus', resume)
    document.addEventListener('visibilitychange', resume)
  })
  watch(
    id,
    () => {
      stop()
      task.value = null
      workflow.value = null
      events.value = []
      sources.value = []
      reports.value = []
      usages.value = []
      salesData.value = { batch: null, records: [], metrics: [] }
      loading.value = true
      error.value = ''
      connection.value = 'connecting'
      void refresh()
      poll = setInterval(() => {
        if (!document.hidden) void refresh()
      }, 5000)
    },
    { immediate: true },
  )
  onBeforeUnmount(() => {
    disposed = true
    window.removeEventListener('online', resume)
    window.removeEventListener('focus', resume)
    document.removeEventListener('visibilitychange', resume)
    stop()
    refreshAgain = false
  })

  return {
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
  }
}

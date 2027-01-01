import { defineComponent, h, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../src/api'
import { useTask } from '../src/composables/useTask'
import type { Task } from '../src/types'
import type { StreamCallbacks } from '../src/lib/eventStream'

const streams = vi.hoisted(() => ({ open: vi.fn() }))
vi.mock('../src/lib/eventStream', () => ({ openTaskStream: streams.open }))
const callbacks: StreamCallbacks[] = []
const closes: ReturnType<typeof vi.fn>[] = []
const baseTask = (id: string, status: Task['status'] = 'writing') =>
  ({ id, status, topic: id }) as Task
beforeEach(() => {
  vi.useFakeTimers()
  callbacks.length = 0
  closes.length = 0
  streams.open.mockImplementation((_id, _after, callback: StreamCallbacks) => {
    callbacks.push(callback)
    const close = vi.fn()
    closes.push(close)
    return close
  })
  vi.spyOn(api, 'task').mockImplementation(async (id) => baseTask(id))
  vi.spyOn(api, 'workflow').mockResolvedValue({} as never)
  vi.spyOn(api, 'sources').mockResolvedValue([])
  vi.spyOn(api, 'reports').mockResolvedValue([])
  vi.spyOn(api, 'usages').mockResolvedValue([])
  vi.spyOn(api, 'salesData').mockResolvedValue({ batch: null, records: [], metrics: [] })
  vi.spyOn(api, 'events').mockResolvedValue([])
})
afterEach(() => vi.useRealTimers())
function harness() {
  const id = ref('one')
  let state!: ReturnType<typeof useTask>
  const wrapper = mount(
    defineComponent({
      setup() {
        state = useTask(id)
        return () => h('div')
      },
    }),
  )
  return {
    id,
    wrapper,
    get state() {
      return state
    },
  }
}
describe('task lifecycle isolation', () => {
  it('ignores late action refreshes after the page has unmounted', async () => {
    const view = harness()
    await flushPromises()
    view.wrapper.unmount()
    await view.state.refresh()
    expect(api.task).toHaveBeenCalledTimes(1)
  })
  it('stops the stream when execution reaches a terminal status', async () => {
    const view = harness()
    await flushPromises()
    vi.mocked(api.task).mockResolvedValue(baseTask('one', 'failed'))
    await view.state.refresh()
    expect(closes[0]).toHaveBeenCalledOnce()
    expect(view.state.connection.value).toBe('closed')
    view.wrapper.unmount()
  })
  it('disconnects old tasks and rejects late frames after navigation', async () => {
    const view = harness()
    await flushPromises()
    view.id.value = 'two'
    await flushPromises()
    callbacks[0].onEvent({ sequence: 99, event_type: 'task.created' } as never)
    expect(view.state.task.value?.id).toBe('two')
    expect(view.state.events.value).toEqual([])
    expect(closes[0]).toHaveBeenCalledOnce()
    view.wrapper.unmount()
  })
  it('does not apply a stale snapshot that resolves after switching tasks', async () => {
    let release!: (task: Task) => void
    vi.mocked(api.task).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          release = resolve
        }),
    )
    const view = harness()
    view.id.value = 'two'
    await flushPromises()
    release(baseTask('one'))
    await flushPromises()
    expect(view.state.task.value?.id).toBe('two')
    expect(streams.open).toHaveBeenCalledTimes(1)
    expect(streams.open.mock.calls.at(-1)?.[0]).toBe('two')
    view.wrapper.unmount()
  })
  it('keeps polling as a fallback when stream delivery is unavailable', async () => {
    const view = harness()
    await flushPromises()
    await vi.advanceTimersByTimeAsync(5000)
    await flushPromises()
    expect(api.task).toHaveBeenCalledTimes(2)
    view.wrapper.unmount()
    await vi.advanceTimersByTimeAsync(10000)
    expect(api.task).toHaveBeenCalledTimes(2)
  })
  it('recovers immediately on online, focus and visible events and removes listeners on unmount', async () => {
    const view = harness()
    await flushPromises()
    vi.mocked(api.task).mockRejectedValueOnce(new Error('网络中断'))
    await view.state.refresh()
    expect(view.state.error.value).toBe('网络中断')
    window.dispatchEvent(new Event('online'))
    await flushPromises()
    expect(view.state.error.value).toBe('')
    expect(api.task).toHaveBeenCalledTimes(3)
    window.dispatchEvent(new Event('focus'))
    await flushPromises()
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(api.task).toHaveBeenCalledTimes(5)
    view.wrapper.unmount()
    window.dispatchEvent(new Event('online'))
    window.dispatchEvent(new Event('focus'))
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(api.task).toHaveBeenCalledTimes(5)
  })
  it('merges replayed and polled events without duplicates after reconnecting', async () => {
    const view = harness()
    await flushPromises()
    const event = { sequence: 2, event_type: 'node.completed' } as never
    callbacks[0].onEvent(event)
    vi.mocked(api.events).mockResolvedValue([
      event,
      { sequence: 3, event_type: 'workflow.paused' } as never,
    ])
    window.dispatchEvent(new Event('online'))
    await flushPromises()
    callbacks[0].onEvent(event)
    expect(view.state.events.value.map((item) => item.sequence)).toEqual([2, 3])
    view.wrapper.unmount()
  })
})

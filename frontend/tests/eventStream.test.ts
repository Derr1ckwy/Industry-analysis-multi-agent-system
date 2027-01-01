import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { openTaskStream } from '../src/lib/eventStream'

class FakeEventSource extends EventTarget {
  static instances: FakeEventSource[] = []
  onopen: (() => void) | null = null
  onerror: (() => void) | null = null
  close = vi.fn()
  constructor(public url: string) {
    super()
    FakeEventSource.instances.push(this)
  }
  frame(payload: unknown) {
    this.dispatchEvent(new MessageEvent('task', { data: JSON.stringify(payload) }))
  }
}
beforeEach(() => {
  FakeEventSource.instances = []
  vi.stubGlobal('EventSource', FakeEventSource)
})
afterEach(() => vi.unstubAllGlobals())
describe('resumable task stream', () => {
  it('uses the last persisted event sequence when opening the stream', () => {
    openTaskStream('task/id', 8, { onEvent: vi.fn(), onState: vi.fn() })
    expect(FakeEventSource.instances[0].url).toBe('/api/tasks/task%2Fid/events/stream?after=8')
  })
  it('deduplicates replayed and out-of-order events', () => {
    const onEvent = vi.fn()
    openTaskStream('task', 3, { onEvent, onState: vi.fn() })
    const stream = FakeEventSource.instances[0]
    for (const sequence of [3, 4, 4, 2, 5]) stream.frame({ sequence, event_type: 'node.completed' })
    expect(onEvent.mock.calls.map((call) => call[0].sequence)).toEqual([4, 5])
  })
  it('survives malformed frames and reports reconnection', () => {
    const onEvent = vi.fn()
    const onState = vi.fn()
    openTaskStream('task', 0, { onEvent, onState })
    const stream = FakeEventSource.instances[0]
    stream.dispatchEvent(new MessageEvent('task', { data: '{' }))
    stream.frame({ sequence: 'wrong' })
    stream.onerror?.()
    stream.onopen?.()
    expect(onEvent).not.toHaveBeenCalled()
    expect(onState.mock.calls.map((call) => call[0])).toEqual([
      'connecting',
      'reconnecting',
      'live',
    ])
  })
  it('closes on navigation and ignores late frames', () => {
    const onEvent = vi.fn()
    const close = openTaskStream('task', 0, { onEvent, onState: vi.fn() })
    const stream = FakeEventSource.instances[0]
    close()
    stream.frame({ sequence: 1, event_type: 'task.created' })
    expect(stream.close).toHaveBeenCalledOnce()
    expect(onEvent).not.toHaveBeenCalled()
  })
})

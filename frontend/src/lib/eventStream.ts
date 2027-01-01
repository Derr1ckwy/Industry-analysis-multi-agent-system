import type { TaskEvent } from '../types'

export interface StreamCallbacks {
  onEvent: (event: TaskEvent) => void
  onState: (state: 'connecting' | 'live' | 'reconnecting' | 'closed') => void
}

export function openTaskStream(taskId: string, after: number, callbacks: StreamCallbacks) {
  let sequence = after
  let closed = false
  callbacks.onState('connecting')
  const stream = new EventSource(
    `/api/tasks/${encodeURIComponent(taskId)}/events/stream?after=${after}`,
  )
  stream.onopen = () => {
    if (!closed) callbacks.onState('live')
  }
  stream.addEventListener('task', (raw) => {
    if (closed) return
    try {
      const event = JSON.parse((raw as MessageEvent).data) as TaskEvent
      if (
        !Number.isInteger(event.sequence) ||
        event.sequence <= sequence ||
        typeof event.event_type !== 'string'
      )
        return
      sequence = event.sequence
      callbacks.onEvent(event)
    } catch {
      /* Ignore malformed frames; polling remains available. */
    }
  })
  stream.onerror = () => {
    if (!closed) callbacks.onState('reconnecting')
  }
  // EventSource reconnects with Last-Event-ID; the server takes max(after, Last-Event-ID).
  return () => {
    closed = true
    stream.close()
    callbacks.onState('closed')
  }
}

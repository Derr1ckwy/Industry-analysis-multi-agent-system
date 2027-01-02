import { describe, expect, it } from 'vitest'
import { completedNodes, nodeLabels } from '../src/lib/presentation'
import type { TaskEvent } from '../src/types'

describe('report generation presentation', () => {
  it('labels section writers and the global editor', () => {
    expect(nodeLabels['analyst.section_01']).toContain('数据口径')
    expect(nodeLabels['analyst.section_06']).toContain('解释与局限')
    expect(nodeLabels.editor).toBe('全局统稿')
  })
})

describe('progress for a revised report', () => {
  it('resets review progress when a new writing round starts while keeping research progress', () => {
    const events = ['planner', 'researcher', 'analyst', 'verifier', 'reviewer'].map(
      (node, index) =>
        ({
          sequence: index + 1,
          node,
          event_type: 'node.completed',
        }) as TaskEvent,
    )
    events.push({ sequence: 6, node: 'analyst', event_type: 'node.started' } as TaskEvent)
    expect([...completedNodes(events)]).toEqual(['planner', 'researcher'])
  })
})

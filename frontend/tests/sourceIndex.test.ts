import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import SourcePanel from '../src/components/SourcePanel.vue'
import { api } from '../src/api'

describe('semantic source index actions', () => {
  it('rebuilds the current task index and shows the server result', async () => {
    const reindex = vi.spyOn(api, 'reindexSources').mockResolvedValue({
      backend: 'chroma',
      indexed_chunks: 2,
      message: '已为当前任务重建 2 个证据分块的语义索引。',
    })
    const wrapper = mount(SourcePanel, {
      props: { taskId: 'task-1', status: 'created', sources: [] },
    })

    const button = wrapper.findAll('button').find((item) => item.text().includes('重建语义索引'))
    expect(button).toBeDefined()
    await button!.trigger('click')
    await flushPromises()

    expect(reindex).toHaveBeenCalledWith('task-1')
    expect(wrapper.get('[role="status"]').text()).toContain('重建 2 个证据分块')
    expect(wrapper.emitted('changed')).toHaveLength(1)
  })
})

import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ReportExport from '../src/components/ReportExport.vue'
import { api, request } from '../src/api'
import type { Report, ReportExport as ExportRecord } from '../src/types'

const report = { id: 'report-2', version: 2, status: 'draft', content_md: '# Saved' } as Report
const artifact = {
  id: 'artifact',
  filename: 'report_v2_draft.md',
  version: 2,
  report_status: 'draft',
} as ExportRecord
let createUrl: ReturnType<typeof vi.fn>
let revoke: ReturnType<typeof vi.fn>
let anchorClick: ReturnType<typeof vi.spyOn>
beforeEach(() => {
  vi.useFakeTimers()
  createUrl = vi.fn().mockReturnValue('blob:report-download')
  revoke = vi.fn()
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: revoke }))
  anchorClick = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  vi.spyOn(api, 'exportReport').mockResolvedValue(artifact)
  vi.spyOn(api, 'downloadReport').mockResolvedValue(new Blob(['# Saved']))
})
afterEach(() => {
  vi.runOnlyPendingTimers()
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
function mountExport(unsaved = false) {
  return mount(ReportExport, { props: { taskId: 'task-1', report, unsaved } })
}
describe('report export', () => {
  it('downloads the chosen persisted version and revokes its object URL', async () => {
    const wrapper = mountExport(true)
    expect(wrapper.text()).toContain('下载内容为已保存版本')
    await wrapper.findAll('button')[0]!.trigger('click')
    await flushPromises()
    expect(api.exportReport).toHaveBeenCalledWith(
      'task-1',
      'report-2',
      'md',
      expect.any(AbortSignal),
    )
    expect(api.downloadReport).toHaveBeenCalledWith(
      'task-1',
      'report-2',
      'artifact',
      expect.any(AbortSignal),
    )
    expect(anchorClick).toHaveBeenCalledOnce()
    expect(wrapper.get('[role="status"]').text()).toContain('V2 草稿')
    expect(revoke).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1000)
    expect(revoke).toHaveBeenCalledWith('blob:report-download')
    wrapper.unmount()
  })
  it('disables both buttons during generation and permits retry on failure', async () => {
    let fail!: (reason: Error) => void
    vi.mocked(api.exportReport).mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          fail = reject
        }),
    )
    const wrapper = mountExport()
    await wrapper.findAll('button')[1]!.trigger('click')
    expect(
      wrapper.findAll('button').every((button) => button.attributes('disabled') !== undefined),
    ).toBe(true)
    fail(new Error('存储不可用'))
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('存储不可用')
    expect(api.downloadReport).not.toHaveBeenCalled()
    await wrapper.findAll('button')[1]!.trigger('click')
    await flushPromises()
    expect(api.exportReport).toHaveBeenLastCalledWith(
      'task-1',
      'report-2',
      'docx',
      expect.any(AbortSignal),
    )
    wrapper.unmount()
  })
  it('does not download after switching version or leaving the workbench', async () => {
    let resolve!: (value: Blob) => void
    vi.mocked(api.downloadReport).mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolve = done
        }),
    )
    const wrapper = mountExport()
    await wrapper.findAll('button')[0]!.trigger('click')
    await flushPromises()
    const signal = vi.mocked(api.downloadReport).mock.calls[0]![3]!
    wrapper.unmount()
    expect(signal.aborted).toBe(true)
    resolve(new Blob(['old version']))
    await flushPromises()
    expect(createUrl).not.toHaveBeenCalled()
  })
  it('keeps binary responses as blobs and retains structured download errors', async () => {
    vi.mocked(api.downloadReport).mockRestore()
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(new Response('binary')))
    const blob = await request<Blob>('/download', {}, 'blob')
    expect(blob.size).toBe(6)
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(
          new Response(
            JSON.stringify({ error: { code: 'export_unavailable', request_id: 'req-export' } }),
            { status: 409 },
          ),
        ),
    )
    await expect(api.downloadReport('task', 'report', 'missing')).rejects.toMatchObject({
      status: 409,
      requestId: 'req-export',
      message: '导出文件已丢失或校验失败，请重新导出。',
    })
  })
})

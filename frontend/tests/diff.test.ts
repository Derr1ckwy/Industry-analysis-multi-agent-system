import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ReportDiff from '../src/components/ReportDiff.vue'
import { api } from '../src/api'
import type { Report, ReportDiff as Comparison } from '../src/types'

const versions: Report[] = [3, 2, 1].map((version) => ({
  id: `r${version}`,
  task_id: 'task',
  version,
  content_md: `版本 ${version}`,
  created_by: version === 3 ? 'human' : 'workflow',
  status: 'draft',
  created_at: '2026-10-24T00:00:00Z',
}))
function comparison(targetId = 'r3', baseId = 'r2'): Comparison {
  const target = versions.find((report) => report.id === targetId)!
  const base = versions.find((report) => report.id === baseId)!
  return {
    base,
    target,
    has_changes: true,
    added_lines: 1,
    removed_lines: 1,
    unchanged_lines: 1,
    base_ends_with_newline: false,
    target_ends_with_newline: false,
    hunks: [
      {
        old_start: 1,
        old_count: 2,
        new_start: 1,
        new_count: 2,
        lines: [
          { kind: 'context', old_line: 1, new_line: 1, text: '# 研究报告' },
          { kind: 'removed', old_line: 2, new_line: null, text: '原结论 [1]' },
          { kind: 'added', old_line: null, new_line: 2, text: '修订结论 [2]' },
        ],
      },
    ],
  }
}
beforeEach(() =>
  vi
    .spyOn(api, 'reportDiff')
    .mockImplementation(async (_task, target, base) => comparison(target, base)),
)
afterEach(() => vi.restoreAllMocks())
function open(reports = versions, initialTargetId = 'r3') {
  return mount(ReportDiff, { props: { taskId: 'task', reports, initialTargetId, unsaved: false } })
}

describe('persisted report comparison', () => {
  it('defaults to the previous saved version and offers only earlier baselines', async () => {
    const wrapper = open()
    await flushPromises()
    expect(api.reportDiff).toHaveBeenCalledExactlyOnceWith(
      'task',
      'r3',
      'r2',
      3,
      expect.any(AbortSignal),
    )
    expect(
      wrapper
        .get('[aria-label="对比基准版本"]')
        .findAll('option')
        .map((option) => option.attributes('value')),
    ).toEqual(['r2', 'r1'])
    expect(wrapper.get('.comparison-summary').text()).toContain('V2 → V3')
    expect(wrapper.get('tr.added').text()).toContain('修订结论 [2]')
    expect(wrapper.get('tr.removed').text()).toContain('原结论 [1]')
    await wrapper.get('[aria-label="对比基准版本"]').setValue('r1')
    await wrapper.get('[aria-label="差异上下文行数"]').setValue('0')
    await flushPromises()
    expect(api.reportDiff).toHaveBeenLastCalledWith('task', 'r3', 'r1', 0, expect.any(AbortSignal))
    wrapper.unmount()
  })
  it('has meaningful empty and first-version states without sending invalid requests', async () => {
    const wrapper = open([], '')
    await flushPromises()
    expect(wrapper.text()).toContain('还没有已保存的报告')
    await wrapper.setProps({ reports: [versions[2]!], initialTargetId: 'r1' })
    await flushPromises()
    expect(wrapper.text()).toContain('没有上一版可对比')
    expect(wrapper.get('[aria-label="对比基准版本"]').attributes('disabled')).toBeDefined()
    expect(api.reportDiff).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('ignores late results when the selected target changes and aborts on unmount', async () => {
    let oldResolve!: (data: Comparison) => void
    let newResolve!: (data: Comparison) => void
    vi.mocked(api.reportDiff)
      .mockImplementationOnce(
        () =>
          new Promise((done) => {
            oldResolve = done
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise((done) => {
            newResolve = done
          }),
      )
    const wrapper = open()
    await flushPromises()
    const oldSignal = vi.mocked(api.reportDiff).mock.calls[0]![4]!
    await wrapper.get('[aria-label="对比目标版本"]').setValue('r2')
    await flushPromises()
    expect(oldSignal.aborted).toBe(true)
    newResolve(comparison('r2', 'r1'))
    await flushPromises()
    oldResolve(comparison())
    await flushPromises()
    expect(wrapper.get('.comparison-summary').text()).toContain('V1 → V2')
    expect(wrapper.get('.comparison-summary').text()).not.toContain('V2 → V3')
    const currentSignal = vi.mocked(api.reportDiff).mock.calls.at(-1)![4]!
    wrapper.unmount()
    expect(currentSignal.aborted).toBe(true)
  })
  it('isolates task switches even if an aborted service request still resolves', async () => {
    let complete!: (data: Comparison) => void
    vi.mocked(api.reportDiff).mockImplementationOnce(
      () =>
        new Promise((done) => {
          complete = done
        }),
    )
    const wrapper = open()
    await flushPromises()
    await wrapper.setProps({ taskId: 'another-task', reports: [] })
    complete(comparison())
    await flushPromises()
    expect(wrapper.find('.comparison-summary').exists()).toBe(false)
    expect(wrapper.text()).toContain('还没有已保存的报告')
    wrapper.unmount()
  })
  it('preserves the inspected pair when polling discovers another report version', async () => {
    const wrapper = open()
    await flushPromises()
    await wrapper.setProps({
      reports: [{ ...versions[0]!, id: 'r4', version: 4 }, ...versions],
      initialTargetId: 'r4',
    })
    await flushPromises()
    expect((wrapper.get('[aria-label="对比目标版本"]').element as HTMLSelectElement).value).toBe(
      'r3',
    )
    expect(api.reportDiff).toHaveBeenCalledTimes(1)
    await wrapper.setProps({
      reports: versions.map((report) => ({
        ...report,
        status: report.id === 'r3' ? 'published' : report.status,
      })),
    })
    await flushPromises()
    expect(api.reportDiff).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })
  it('renders untrusted Markdown as inert text and explains pending edits', async () => {
    const data = comparison()
    data.hunks[0]!.lines[2]!.text = '<script>window.pwned=true</script><img src=x onerror=alert(1)>'
    vi.mocked(api.reportDiff).mockResolvedValue(data)
    const wrapper = open()
    await wrapper.setProps({ unsaved: true })
    await flushPromises()
    expect(wrapper.find('.line-content script').exists()).toBe(false)
    expect(wrapper.find('.line-content img').exists()).toBe(false)
    expect(wrapper.get('tr.added .line-content').text()).toContain('<script>')
    expect(wrapper.text()).toContain('未提交的正文编辑，不参与版本对比')
    wrapper.unmount()
  })
  it('keeps selections on failure, retries and distinguishes identical text', async () => {
    vi.mocked(api.reportDiff).mockRejectedValueOnce(new Error('服务暂时不可用'))
    const data = {
      ...comparison(),
      hunks: [],
      has_changes: false,
      added_lines: 0,
      removed_lines: 0,
    }
    vi.mocked(api.reportDiff).mockResolvedValueOnce(data)
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('服务暂时不可用')
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('两个版本的正文相同')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(api.reportDiff).toHaveBeenLastCalledWith('task', 'r3', 'r2', 3, expect.any(AbortSignal))
    wrapper.unmount()
  })
  it('explains a final-newline-only change without inventing changed lines', async () => {
    vi.mocked(api.reportDiff).mockResolvedValue({
      ...comparison(),
      hunks: [],
      added_lines: 0,
      removed_lines: 0,
      target_ends_with_newline: true,
    })
    const wrapper = open()
    await flushPromises()
    expect(wrapper.text()).toContain('文件末尾换行已增加')
    expect(wrapper.find('.comparison-empty').exists()).toBe(false)
    expect(wrapper.find('table').exists()).toBe(false)
    wrapper.unmount()
  })
})

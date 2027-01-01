import { ref } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../src/api'
import TaskDetail from '../src/views/TaskDetail.vue'

const hook = vi.hoisted(() => ({ use: vi.fn() }))
vi.mock('../src/composables/useTask', () => ({ useTask: hook.use }))

let taskState: ReturnType<typeof ref<any>>
let reportState: ReturnType<typeof ref<any>>
let workflowState: ReturnType<typeof ref<any>>
const refresh = vi.fn().mockResolvedValue(undefined)
beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value() {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value() {
      this.removeAttribute('open')
    },
  })
  taskState = ref({
    id: 'task',
    topic: '测试研究',
    report_month: null,
    statistical_object: '中国新能源汽车',
    statistical_caliber: '批发销量（含出口）',
    status: 'waiting_human',
    research_goal: '',
    report_length: 5000,
    audience: '研究员',
    revision_count: 0,
    created_at: '2026-10-24T00:00:00Z',
  })
  reportState = ref([{ id: 'report-1', version: 1, content_md: '# 原始报告' }])
  workflowState = ref({
    draft_markdown: '# 原始报告',
    final_report: '',
    evidence_items: [],
    citation_review: {},
    ai_review: {},
    outline: [],
  })
  hook.use.mockReturnValue({
    task: taskState,
    workflow: workflowState,
    sources: ref([]),
    events: ref([]),
    reports: reportState,
    usages: ref([]),
    salesData: ref({ batch: null, records: [], metrics: [] }),
    error: ref(''),
    loading: ref(false),
    connection: ref('live'),
    refresh,
  })
  vi.spyOn(api, 'review').mockResolvedValue({ status: 'queued' } as never)
  vi.spyOn(api, 'cancel').mockResolvedValue({ status: 'cancelled' } as never)
})
function mountDetail() {
  return mount(TaskDetail, {
    props: { id: 'task' },
    global: {
      stubs: {
        RouterLink: { template: '<a><slot /></a>' },
        SourcePanel: true,
        SalesDataPanel: {
          props: ['taskId', 'status', 'reportMonth', 'dataset'],
          template: '<div />',
        },
        MarkdownReport: true,
      },
    },
  })
}
async function click(wrapper: VueWrapper, text: string) {
  const button = wrapper.findAll('button').find((item) => item.text() === text)
  expect(button, `button: ${text}`).toBeDefined()
  await button!.trigger('click')
  await flushPromises()
}
describe('human review controls', () => {
  it('requires returning to the report before approving from the comparison view', async () => {
    const wrapper = mountDetail()
    await click(wrapper, '版本对比')
    await click(wrapper, '通过并发布')
    expect(wrapper.get('[role="alert"]').text()).toContain('切回“研究报告”')
    expect(api.review).not.toHaveBeenCalled()
    expect(wrapper.get('dialog').attributes('open')).toBeUndefined()
    wrapper.unmount()
  })
  it('requires feedback before a rejection can be confirmed', async () => {
    const wrapper = mountDetail()
    await click(wrapper, '驳回并修订')
    expect(wrapper.get('[role="alert"]').text()).toContain('填写具体的修改意见')
    expect(api.review).not.toHaveBeenCalled()
    expect(wrapper.get('dialog').attributes('open')).toBeUndefined()
    wrapper.unmount()
  })
  it('submits an approval only after explicit confirmation and still shows queued acceptance', async () => {
    const wrapper = mountDetail()
    await click(wrapper, '通过并发布')
    expect(api.review).not.toHaveBeenCalled()
    expect(wrapper.get('dialog').attributes('open')).toBeDefined()
    await click(wrapper, '确认发布')
    expect(api.review).toHaveBeenCalledExactlyOnceWith('task', {
      action: 'approve',
      feedback: '',
      expected_report_id: 'report-1',
    })
    expect(wrapper.get('[role="status"]').text()).toContain('正在发布')
    expect(wrapper.text()).toContain('待人工审核')
    taskState.value = { ...taskState.value, status: 'completed' }
    await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain('报告已发布')
    wrapper.unmount()
  })
  it('preserves report edits when the editor is collapsed before approval', async () => {
    const wrapper = mountDetail()
    // The composable mock already has a snapshot; trigger the same transition as a real load.
    taskState.value = { ...taskState.value, status: 'writing' }
    await flushPromises()
    taskState.value = { ...taskState.value, status: 'waiting_human' }
    await flushPromises()
    await click(wrapper, '编辑后通过')
    await wrapper.get('textarea.markdown-editor').setValue('# 人工修订报告')
    await click(wrapper, '收起正文编辑')
    await click(wrapper, '通过并发布')
    await click(wrapper, '确认发布')
    expect(api.review).toHaveBeenCalledWith('task', {
      action: 'approve',
      expected_report_id: 'report-1',
      feedback: '',
      edited_content: '# 人工修订报告',
    })
    wrapper.unmount()
  })
  it('keeps feedback after a rejected request so the user can retry', async () => {
    vi.mocked(api.review).mockRejectedValue(new Error('当前执行队列已满，请稍后重试。'))
    const wrapper = mountDetail()
    await wrapper.get('textarea').setValue('请补充原始数据。')
    await click(wrapper, '驳回并修订')
    await click(wrapper, '确认驳回')
    expect((wrapper.get('textarea').element as HTMLTextAreaElement).value).toBe('请补充原始数据。')
    expect(wrapper.get('[role="alert"]').text()).toContain('队列已满')
    wrapper.unmount()
  })
  it('preserves stale edits and feedback until the user explicitly loads the new report', async () => {
    const wrapper = mountDetail()
    await click(wrapper, '编辑后通过')
    await wrapper.get('textarea.markdown-editor').setValue('# 未提交编辑')
    await wrapper.get('textarea[rows="3"]').setValue('旧版意见')
    reportState.value = [{ id: 'report-2', version: 2, content_md: '# 新报告' }]
    workflowState.value = { ...workflowState.value, draft_markdown: '# 新报告' }
    await flushPromises()
    expect((wrapper.get('textarea.markdown-editor').element as HTMLTextAreaElement).value).toBe(
      '# 未提交编辑',
    )
    await click(wrapper, '通过并发布')
    expect(api.review).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('当前输入已保留')
    await click(wrapper, '放弃当前输入并载入新版')
    expect((wrapper.get('textarea[rows="3"]').element as HTMLTextAreaElement).value).toBe('')
    await click(wrapper, '通过并发布')
    await click(wrapper, '确认发布')
    expect(api.review).toHaveBeenCalledWith('task', {
      action: 'approve',
      feedback: '',
      expected_report_id: 'report-2',
    })
    wrapper.unmount()
  })
  it('keeps the confirmed report token when a newer version arrives while the dialog is open', async () => {
    const wrapper = mountDetail()
    await click(wrapper, '通过并发布')
    reportState.value = [{ id: 'report-2', version: 2, content_md: '# 新报告' }]
    workflowState.value = { ...workflowState.value, draft_markdown: '# 新报告' }
    await flushPromises()
    await click(wrapper, '确认发布')
    expect(api.review).toHaveBeenCalledWith('task', {
      action: 'approve',
      feedback: '',
      expected_report_id: 'report-1',
    })
    wrapper.unmount()
  })
  it('renders structured issues returned by the model reviewer', () => {
    workflowState.value.ai_review = {
      decision: 'reject',
      comments: '需要修订',
      issues: ['同比环比及变化趋势：同比基期与指标记录不一致'],
    }
    const wrapper = mountDetail()

    expect(wrapper.get('.review-issues').text()).toContain('同比基期与指标记录不一致')
    wrapper.unmount()
  })
})

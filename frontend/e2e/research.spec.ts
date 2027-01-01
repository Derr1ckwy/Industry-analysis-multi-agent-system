import { expect, test, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { execFileSync } from 'node:child_process'

function pdfFixture(kind: 'text' | 'encrypted' | 'invalid' | 'blank') {
  return {
    name: `${kind}.pdf`,
    mimeType: 'application/pdf',
    buffer: Buffer.from(
      execFileSync('python', ['../scripts/acceptance_fixtures.py', kind], {
        encoding: 'utf8',
      }).trim(),
      'base64',
    ),
  }
}

function salesCsv() {
  const rows = [
    ['2024-01', '8'],
    ['2024-02', '7'],
    ['2024-03', '10'],
    ['2025-01', '9'],
    ['2025-02', '8'],
    ['2025-03', '12'],
  ]
  return [
    'month,object,caliber,sales,unit,source_url,published_at',
    ...rows.map(
      ([month, sales]) =>
        `${month},中国新能源汽车,批发销量（含出口）,${sales},万辆,https://fixture.example/sales/${month},2025-04-10`,
    ),
  ].join('\n')
}

async function importSales(page: Page, version = 1) {
  await page.getByLabel('上传销量数据').setInputFiles({
    name: '合成销量数据.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(salesCsv()),
  })
  await expect(page.getByText(`数据 V${version} · 校验通过`, { exact: true })).toBeVisible()
}

async function createTask(page: Page, topic: string, withSales = true) {
  await page.goto('/')
  await page.getByRole('button', { name: '新建分析', exact: true }).click()
  await page.getByLabel('报告月份').fill('2025-03')
  await page.getByLabel('报告标题（可选）').fill(topic)
  await page.getByLabel('研究说明').fill('核对销量指标，所有事实结论保留来源引用。')
  await page.getByRole('button', { name: '创建分析任务', exact: true }).click()
  await expect(page.getByRole('heading', { name: topic, exact: true })).toBeVisible()
  if (withSales) await importSales(page)
}

test('public sales collection imports data and displays provenance', async ({ page }) => {
  await createTask(page, '公开数据源自动导入验收', false)
  await page.getByRole('button', { name: '自动获取公开销量', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('自动导入并完成指标计算')
  await expect(page.locator('.collection-info')).toContainText('公开网页自动采集')
  await expect(page.locator('.collection-info')).toContainText('本次写入 6 条记录')
  await expect(page.locator('.metric-grid')).toContainText('120,000辆')
  await expect(page.locator('.metric-grid')).toContainText('50%')
  await expect(page.locator('.metric-grid')).toContainText('20%')
  await expect(page.locator('.metric-grid')).toContainText('290,000辆')
})

test('lexical retrieval mode explains that vector reindexing is unnecessary', async ({ page }) => {
  await createTask(page, '词项索引提示验收')
  await page.getByRole('button', { name: '重建语义索引', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('当前使用词项检索，无需重建向量索引')
})

test('rejected CSV is actionable and a corrected batch drives metrics and trend charts', async ({
  page,
}, testInfo) => {
  await createTask(page, '销量数据校验与趋势验收', false)
  const invalid = salesCsv().replace(
    '2025-03,中国新能源汽车,批发销量（含出口）,12,万辆',
    '2025-03,中国新能源汽车,批发销量（含出口）,-12,万辆',
  )
  await page.getByLabel('上传销量数据').setInputFiles({
    name: '错误销量数据.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(invalid),
  })
  await expect(page.getByText('数据 V1 · 校验未通过', { exact: true })).toBeVisible()
  await expect(page.locator('.validation-errors')).toContainText('销量不能为负数')
  await expect(page.getByRole('button', { name: '生成月报', exact: true })).toBeDisabled()

  await importSales(page, 2)
  await expect(page.locator('.metric-grid')).toContainText('120,000辆')
  await expect(page.locator('.metric-grid')).toContainText('50%')
  await expect(page.locator('.metric-grid')).toContainText('20%')
  await expect(page.locator('.metric-grid')).toContainText('290,000辆')
  await expect(page.getByRole('img', { name: '月度销量趋势图' })).toBeVisible()
  await expect(page.getByRole('button', { name: '生成月报', exact: true })).toBeEnabled()
  await page.screenshot({ path: testInfo.outputPath('sales-data-dashboard.png'), fullPage: true })
})

test('evidence → rejection → revised report → edited approval → persistent versions', async ({
  page,
}, testInfo) => {
  const pageErrors: string[] = []
  page.on('pageerror', (error) => pageErrors.push(error.message))
  await createTask(page, '新能源汽车动力电池行业研究')
  await page.getByLabel('上传解释性资料').setInputFiles({
    name: '动力电池研究资料.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from(
      '动力电池行业研究资料：本资料为毕业设计演示样本，并非真实统计。样本企业的动力电池产量为100个单位。行业技术趋势包括高安全性电池和回收利用。新能源汽车市场发展需要完善充电基础设施。',
    ),
  })
  await expect(page.getByText('1 个证据分块', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '查看证据', exact: true }).click()
  await expect(page.locator('.chunk-item')).toContainText('并非真实统计')
  await page.getByRole('button', { name: '关闭证据分块' }).click()
  await page.getByRole('button', { name: '生成月报', exact: true }).click()
  await expect(page.locator('.task-meta .status-badge')).toHaveText('待人工审核')
  await expect(page.locator('.trend-chart-image')).toBeVisible()
  expect(
    await page.locator('.trend-chart-image').evaluate((img: HTMLImageElement) => img.naturalWidth),
  ).toBeGreaterThan(0)
  await expect(page.locator('.markdown-report')).toContainText('[1]')
  await page.getByRole('button', { name: '驳回并修订', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('填写具体的修改意见')
  await page.getByLabel('审核意见').fill('请补充样本数据的局限性。')
  await page.getByRole('button', { name: '驳回并修订', exact: true }).click()
  await page.getByRole('button', { name: '确认驳回', exact: true }).click()
  await expect(page.locator('.markdown-report')).toContainText('请补充样本数据的局限性')
  await expect(page.locator('.task-meta .status-badge')).toHaveText('待人工审核')
  await expect(page.getByLabel('报告版本').locator('option')).toHaveCount(3)
  await page.getByRole('button', { name: '编辑后通过', exact: true }).click()
  const editor = page.getByLabel('报告正文（Markdown）')
  await editor.fill(
    (await editor.inputValue()) +
      '\n\n## 人工复核说明\n本报告已核对演示资料的来源与局限。\n<script>window.__reportXss = true</script>',
  )
  await page.getByRole('button', { name: '收起正文编辑', exact: true }).click()
  await page.getByRole('button', { name: '通过并发布', exact: true }).click()
  await page.getByRole('button', { name: '确认发布', exact: true }).click()
  await expect(page.locator('.task-meta .status-badge')).toHaveText('已完成')
  await expect(page.locator('.markdown-report')).toContainText('人工复核说明')
  expect(
    await page.evaluate(() => (window as unknown as Record<string, unknown>).__reportXss),
  ).toBeUndefined()
  await page.reload()
  await expect(page.locator('.task-meta .status-badge')).toHaveText('已完成')
  await expect(page.locator('.markdown-report')).toContainText('人工复核说明')
  await expect(page.getByLabel('报告版本').locator('option')).toHaveCount(4)
  const versionOne = await page
    .getByLabel('报告版本')
    .locator('option')
    .filter({ hasText: 'V1' })
    .getAttribute('value')
  await page.getByLabel('报告版本').selectOption(versionOne!)
  await expect(page.locator('.markdown-report')).not.toContainText('人工复核说明')
  await page.getByLabel('报告版本').selectOption('')
  await page.getByRole('button', { name: /运行记录/ }).click()
  await expect(page.locator('.event-timeline')).toContainText('报告已发布')
  await page.getByRole('button', { name: '研究报告', exact: true }).click()
  await page.screenshot({ path: testInfo.outputPath('research-completed.png'), fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(
    page.getByRole('heading', { name: '新能源汽车动力电池行业研究', exact: true }),
  ).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  )
  await page.screenshot({ path: testInfo.outputPath('research-mobile.png'), fullPage: true })
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/')
  await expect(page.locator('.task-table')).toContainText('新能源汽车动力电池行业研究')
  await page.screenshot({ path: testInfo.outputPath('task-center.png'), fullPage: true })
  expect(pageErrors).toEqual([])
})

test('duplicate file and unsafe URL errors remain actionable', async ({ page }) => {
  await createTask(page, '资料校验测试')
  const source = {
    name: 'sample.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('行业研究演示资料。这里是用于文件去重和安全验证的样本。'),
  }
  await page.getByLabel('上传解释性资料').setInputFiles(source)
  await expect(page.getByText('1 个证据分块', { exact: true })).toBeVisible()
  await page.getByLabel('上传解释性资料').setInputFiles(source)
  await expect(page.getByRole('alert')).toContainText('该资料已添加')
  await page.getByLabel('网页资料地址').fill('http://127.0.0.1/private')
  await page.getByRole('button', { name: '添加', exact: true }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page.locator('.source-list > li')).toHaveCount(1)
})

test('failed work retries from its checkpoint and retains failure events', async ({ page }) => {
  await createTask(page, '恢复测试：研究任务')
  await page.getByRole('button', { name: '生成月报', exact: true }).click()
  await expect(page.locator('.task-meta .status-badge')).toHaveText('执行失败')
  await page.getByRole('button', { name: '从检查点重试', exact: true }).click()
  await expect(page.locator('.task-meta .status-badge')).toHaveText('待人工审核')
  await page.getByRole('button', { name: /运行记录/ }).click()
  await expect(page.locator('.event-timeline')).toContainText('执行中断')
})

test('a running task can be cancelled and remains cancelled on refresh', async ({ page }) => {
  await createTask(page, '取消测试：研究任务')
  await page.getByRole('button', { name: '生成月报', exact: true }).click()
  await page.getByRole('button', { name: '取消任务', exact: true }).click()
  await page.getByRole('button', { name: '确认取消', exact: true }).click()
  await expect(page.locator('.task-meta .status-badge')).toHaveText('已取消')
  await page.reload()
  await expect(page.locator('.task-meta .status-badge')).toHaveText('已取消')
  await expect(page.getByRole('button', { name: '生成月报', exact: true })).toHaveCount(0)
})

test('downloads saved draft, published DOCX and the selected historical version', async ({
  page,
}) => {
  await createTask(page, '报告导出验收')
  await page.getByRole('button', { name: '生成月报', exact: true }).click()
  await expect(page.locator('.task-meta .status-badge')).toHaveText('待人工审核')
  async function download(label: string) {
    const pending = page.waitForEvent('download')
    await page.getByRole('button', { name: label, exact: true }).click()
    const result = await pending
    expect(await result.failure()).toBeNull()
    return result
  }
  await page.getByRole('button', { name: '编辑后通过', exact: true }).click()
  const editor = page.getByLabel('报告正文（Markdown）')
  await editor.fill((await editor.inputValue()) + '\n\n人工修订导出专用标记。')
  await expect(page.locator('.report-export')).toContainText('下载内容为已保存版本')
  const draft = await download('下载 Markdown')
  const draftText = await readFile((await draft.path())!, 'utf8')
  expect(draftText).toContain('V1 · 草稿')
  expect(draftText).not.toContain('人工修订导出专用标记')
  await page.getByRole('button', { name: '通过并发布', exact: true }).click()
  await page.getByRole('button', { name: '确认发布', exact: true }).click()
  await expect(page.locator('.task-meta .status-badge')).toHaveText('已完成')
  const docx = await download('下载 DOCX')
  expect(docx.suggestedFilename()).toMatch(/^report_v2_published_.*\.docx$/)
  const paragraphs = execFileSync(
    'python',
    [
      '-c',
      'import sys; from docx import Document; print("\\n".join(p.text for p in Document(sys.argv[1]).paragraphs))',
      (await docx.path())!,
    ],
    { encoding: 'utf8', env: { ...process.env, PYTHONIOENCODING: 'utf-8' } },
  )
  expect(paragraphs).toContain('人工修订导出专用标记')
  expect(paragraphs).toContain('V2 · 已发布')
  expect(paragraphs).toContain('本版本证据来源')
  const versionOne = await page
    .getByLabel('报告版本')
    .locator('option')
    .filter({ hasText: 'V1' })
    .getAttribute('value')
  await page.getByLabel('报告版本').selectOption(versionOne!)
  const historical = await download('下载 Markdown')
  const historicalText = await readFile((await historical.path())!, 'utf8')
  expect(historicalText).toContain('V1 · 草稿')
  expect(historicalText).not.toContain('人工修订导出专用标记')
})

test('compares revisions and historical baselines safely on desktop and mobile', async ({
  page,
}, testInfo) => {
  await createTask(page, '版本差异演示研究')
  await page.getByRole('button', { name: '生成月报', exact: true }).click()
  await expect(page.locator('.task-meta .status-badge')).toHaveText('待人工审核')
  await page.getByRole('button', { name: '版本对比', exact: true }).click()
  await expect(page.locator('.report-diff')).toContainText('没有上一版可对比')
  await page.getByRole('button', { name: '研究报告', exact: true }).click()
  await page.getByLabel('审核意见').fill('请补充未来风险。')
  await page.getByRole('button', { name: '驳回并修订', exact: true }).click()
  await page.getByRole('button', { name: '确认驳回', exact: true }).click()
  await expect(page.locator('.markdown-report')).toContainText('请补充未来风险')
  await expect(page.locator('.task-meta .status-badge')).toHaveText('待人工审核')
  await page.getByRole('button', { name: '编辑后通过', exact: true }).click()
  const editor = page.getByLabel('报告正文（Markdown）')
  await editor.fill(
    (await editor.inputValue()).replace(
      '当前未登记符合本报告月份的公开政策资料，本报告不作政策归因。',
      '本节资料仍待补齐，结论需进一步验证。',
    ) + '\n\n## 人工差异验收\n新增的人工复核结论。\n<script>window.__diffXss=true</script>',
  )
  await page.getByRole('button', { name: '版本对比', exact: true }).click()
  await expect(page.locator('.comparison-summary')).toContainText('V1 → V2')
  await expect(page.locator('.report-diff')).toContainText('未提交的正文编辑，不参与版本对比')
  await expect(page.locator('.diff-scroll')).not.toContainText('人工差异验收')
  await page.getByRole('button', { name: '通过并发布', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('切回“研究报告”')
  await expect(page.getByRole('dialog')).not.toBeVisible()
  await page.getByRole('button', { name: '研究报告', exact: true }).click()
  await page.getByRole('button', { name: '通过并发布', exact: true }).click()
  await page.getByRole('button', { name: '确认发布', exact: true }).click()
  await expect(page.locator('.task-meta .status-badge')).toHaveText('已完成')
  await page.getByRole('button', { name: '版本对比', exact: true }).click()
  await expect(page.locator('.comparison-summary')).toContainText('V2 → V3')
  await expect(page.locator('.verification-panel')).toContainText('对应当前研究，不随对比版本切换')
  await expect(page.locator('.diff-table tr.removed')).toContainText(
    '当前未登记符合本报告月份的公开政策资料',
  )
  await expect(page.locator('.diff-table tr.added')).toContainText([
    '## 人工差异验收',
    '新增的人工复核结论。',
    '<script>window.__diffXss=true</script>',
  ])
  expect(
    await page.evaluate(() => (window as unknown as Record<string, unknown>).__diffXss),
  ).toBeUndefined()
  await expect(page.locator('.line-content script')).toHaveCount(0)
  const firstId = (await page
    .getByLabel('对比基准版本')
    .locator('option')
    .filter({ hasText: 'V1' })
    .getAttribute('value'))!
  await page.getByLabel('对比基准版本').selectOption(firstId)
  await expect(page.locator('.comparison-summary')).toContainText('V1 → V3')
  await page.getByLabel('差异上下文行数').selectOption('0')
  await expect(page.locator('.diff-table tr.context')).toHaveCount(0)
  await page.getByLabel('差异上下文行数').selectOption('3')
  await expect(page.locator('.diff-table tr.context').first()).toBeVisible()
  await page.getByLabel('版本正文差异，可滚动查看').focus()
  await expect(page.getByLabel('版本正文差异，可滚动查看')).toBeFocused()
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({ path: testInfo.outputPath('version-diff-desktop.png'), fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  )
  await expect(page.getByLabel('对比目标版本')).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('version-diff-mobile.png'), fullPage: true })
  await page.getByLabel('对比目标版本').selectOption(firstId)
  await expect(page.locator('.report-diff')).toContainText('没有上一版可对比')
  await expect(page.locator('.diff-scroll')).toHaveCount(0)
})

test('PDF pages retain provenance while encrypted, broken and textless PDFs are rejected', async ({
  page,
}, testInfo) => {
  await createTask(page, 'PDF资料集成验收')
  for (const [kind, message] of [
    ['encrypted', '暂不支持需要密码的 PDF'],
    ['invalid', 'PDF 无法解析'],
    ['blank', '文件中没有可提取的文本'],
  ] as const) {
    await page.getByLabel('上传解释性资料').setInputFiles(pdfFixture(kind))
    await expect(page.getByRole('alert')).toContainText(message)
    await expect(page.locator('.source-list > li')).toHaveCount(0)
  }
  await page.getByLabel('上传解释性资料').setInputFiles(pdfFixture('text'))
  await expect(page.getByText('2 个证据分块', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '查看证据', exact: true }).click()
  await expect(page.locator('.chunk-item')).toHaveCount(2)
  await expect(page.locator('.chunk-item').nth(0)).toContainText('第 1 页')
  await expect(page.locator('.chunk-item').nth(1)).toContainText('page 2')
  await expect(page.locator('.chunk-item').nth(1)).toContainText('第 2 页')
  await page.screenshot({ path: testInfo.outputPath('pdf-evidence.png'), fullPage: true })
  await page.getByRole('button', { name: '关闭证据分块' }).click()
  await page.getByRole('button', { name: '生成月报', exact: true }).click()
  await expect(page.locator('.task-meta .status-badge')).toHaveText('待人工审核')
  await expect(page.locator('.markdown-report')).toContainText('Synthetic industry evidence')
})

test('web HTML ingestion supports retry and validates redirect destinations', async ({ page }) => {
  await createTask(page, '网页资料集成验收')
  await page
    .getByLabel('网页资料地址')
    .fill(`https://fixture.example/retry?task=${page.url().split('/').at(-1)}`)
  await page.getByRole('button', { name: '添加', exact: true }).click()
  await page.getByRole('button', { name: '抓取正文', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('网页抓取失败')
  await expect(page.locator('.source-state')).toHaveText('失败')
  await page.getByRole('button', { name: '重新抓取', exact: true }).click()
  await expect(page.locator('.source-state')).toHaveText('已就绪')
  await expect(page.locator('.source-list')).toContainText('合成网页行业资料')
  await page.getByRole('button', { name: '查看证据', exact: true }).click()
  await expect(page.locator('.chunk-item')).toContainText('123单位')
  await expect(page.locator('.chunk-item')).not.toContainText('隐藏脚本标记')
  await expect(page.locator('.chunk-item')).not.toContainText('隐藏样式标记')
  await page.getByRole('button', { name: '关闭证据分块' }).click()
  await page.getByLabel('网页资料地址').fill('https://fixture.example/unsafe-redirect')
  await page.getByRole('button', { name: '添加', exact: true }).click()
  await page.getByRole('button', { name: '抓取正文', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('网页地址不符合安全要求')
  await expect(page.locator('.source-list > li').nth(1)).toContainText('失败')
  await page.getByRole('button', { name: '生成月报', exact: true }).click()
  await expect(page.locator('.task-meta .status-badge')).toHaveText('待人工审核')
  await expect(page.locator('.markdown-report')).toContainText('网页验收合成证据')
})

test('polling recovers missed stream events after browser network failure without duplicates', async ({
  page,
  context,
  request,
}) => {
  // Install before navigation so no pre-existing stream can bypass the injected failure.
  await page.route('**/events/stream?**', (route) => route.abort('internetdisconnected'))
  await createTask(page, '断线恢复集成验收')
  const taskPath = new URL(page.url()).pathname
  const apiPath = `/api${taskPath}`
  // Force SSE unavailable so snapshots must recover the task and its event history.
  await expect(page.locator('.connection-label')).toHaveText('连接恢复中 · 定时刷新')
  await context.setOffline(true)
  try {
    await page.getByRole('button', { name: '刷新', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText('无法连接研究服务')
    expect((await request.post(`${apiPath}/start`)).status()).toBe(202)
    await expect
      .poll(async () => (await (await request.get(apiPath)).json()).status)
      .toBe('waiting_human')
  } finally {
    await context.setOffline(false)
  }
  await page.evaluate(() => window.dispatchEvent(new Event('online')))
  await expect(page.locator('.task-meta .status-badge')).toHaveText('待人工审核')
  await expect(page.getByRole('alert')).toHaveCount(0)
  await page.getByRole('button', { name: /运行记录/ }).click()
  async function expectHistory() {
    const events: { sequence: number; event_type: string }[] = await (
      await request.get(`${apiPath}/events`)
    ).json()
    await expect(page.locator('.timeline-item')).toHaveCount(events.length)
    expect(await page.locator('.timeline-item small').allTextContents()).toEqual(
      [...events].reverse().map((event) => `${event.event_type} · #${event.sequence}`),
    )
  }
  await expectHistory()
  await expect(page.locator('.event-timeline')).toContainText('等待人工审核')
  const original = (await (await request.get(`${apiPath}/reports`)).json())[0]
  expect(
    (
      await request.post(`${apiPath}/reviews`, {
        data: {
          action: 'reject',
          feedback: '断线后的轮询修订验收',
          expected_report_id: original.id,
        },
      })
    ).status(),
  ).toBe(202)
  // No stream or online/focus event: the five-second poll must discover the revision.
  await expect(page.locator('.event-timeline')).toContainText('workflow.review_queued')
  await expect(page.locator('.task-meta .status-badge')).toHaveText('待人工审核')
  await expectHistory()
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expectHistory()
  await page.unroute('**/events/stream?**')
  // The existing EventSource must reconnect and replay without creating duplicate entries.
  await expect(page.locator('.connection-label')).toHaveText('实时进度已连接')
  await expectHistory()
})

test('an old tab cannot apply edits or approval to a newly revised report', async ({
  page,
  context,
  request,
}, testInfo) => {
  await createTask(page, '多标签页审核集成验收')
  await page.getByRole('button', { name: '生成月报', exact: true }).click()
  await expect(page.locator('.task-meta .status-badge')).toHaveText('待人工审核')
  const apiPath = `/api${new URL(page.url()).pathname}`
  const other = await context.newPage()
  try {
    await other.goto(page.url())
    await expect(other.locator('.task-meta .status-badge')).toHaveText('待人工审核')
    await other.getByRole('button', { name: '编辑后通过', exact: true }).click()
    await other.getByLabel('报告正文（Markdown）').fill('# 旧标签页未提交编辑')
    await other.getByLabel('审核意见').fill('旧标签页的审核意见')
    // Simulate a stale background tab: writes still reach the real API, reads cannot update it.
    await other.route('**/api/tasks/**', (route) =>
      route.request().method() === 'GET' ? route.abort() : route.continue(),
    )
    await page.getByLabel('审核意见').fill('另一标签页要求补充新版风险。')
    await page.getByRole('button', { name: '驳回并修订', exact: true }).click()
    await page.getByRole('button', { name: '确认驳回', exact: true }).click()
    await expect(page.locator('.markdown-report')).toContainText('另一标签页要求补充新版风险')
    await expect(page.locator('.task-meta .status-badge')).toHaveText('待人工审核')
    await other.getByRole('button', { name: '通过并发布', exact: true }).click()
    const response = other.waitForResponse(
      (response) => response.url().endsWith('/reviews') && response.request().method() === 'POST',
    )
    await other.getByRole('button', { name: '确认发布', exact: true }).click()
    expect((await response).status()).toBe(409)
    await expect(other.getByRole('alert').filter({ hasText: '当前审核未提交' })).toBeVisible()
    await expect(other.getByLabel('报告正文（Markdown）')).toHaveValue('# 旧标签页未提交编辑')
    await expect(other.getByLabel('审核意见')).toHaveValue('旧标签页的审核意见')
    expect((await (await request.get(`${apiPath}/reports`)).json()).length).toBe(2)
    await other.unroute('**/api/tasks/**')
    await other.getByRole('button', { name: '刷新', exact: true }).click()
    await expect(
      other.getByRole('button', { name: '放弃当前输入并载入新版', exact: true }),
    ).toBeVisible()
    await other.screenshot({ path: testInfo.outputPath('review-conflict.png'), fullPage: true })
    await other.setViewportSize({ width: 390, height: 844 })
    expect(
      await other.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true)
    await other.screenshot({
      path: testInfo.outputPath('review-conflict-mobile.png'),
      fullPage: true,
    })
    await other.getByRole('button', { name: '放弃当前输入并载入新版', exact: true }).click()
    await expect(other.getByLabel('审核意见')).toHaveValue('')
    await other.getByRole('button', { name: '通过并发布', exact: true }).click()
    await other.getByRole('button', { name: '确认发布', exact: true }).click()
    await expect(other.locator('.task-meta .status-badge')).toHaveText('已完成')
    await expect(other.locator('.markdown-report')).not.toContainText('旧标签页未提交编辑')
    await page.bringToFront()
    await expect(page.locator('.task-meta .status-badge')).toHaveText('已完成')
  } finally {
    await other.close()
  }
})

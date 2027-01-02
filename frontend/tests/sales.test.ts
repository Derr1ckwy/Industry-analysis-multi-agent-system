import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import SalesDataPanel from '../src/components/SalesDataPanel.vue'
import { api } from '../src/api'
import type { SalesDataset } from '../src/types'

const dataset: SalesDataset = {
  batch: {
    id: 'batch-1',
    task_id: 'task-1',
    version: 1,
    original_filename: 'sales.csv',
    content_hash: 'a'.repeat(64),
    status: 'ready',
    row_count: 2,
    validation_errors: [],
    created_at: '2027-01-01T00:00:00Z',
  },
  records: [
    {
      id: 'record-1',
      batch_id: 'batch-1',
      month: '2025-02',
      statistical_object: '中国新能源汽车',
      statistical_caliber: '批发销量（含出口）',
      sales_volume: 80000,
      original_value: '8',
      original_unit: '万辆',
      source_url: 'https://example.com/2025-02',
      published_at: '2025-03-10',
    },
    {
      id: 'record-2',
      batch_id: 'batch-1',
      month: '2025-03',
      statistical_object: '中国新能源汽车',
      statistical_caliber: '批发销量（含出口）',
      sales_volume: 120000,
      original_value: '12',
      original_unit: '万辆',
      source_url: 'https://example.com/2025-03',
      published_at: '2025-04-10',
    },
  ],
  metrics: [
    ['monthly', 120000, '辆'],
    ['mom', 50, '%'],
    ['yoy', 20, '%'],
    ['ytd', 290000, '辆'],
  ].map(([type, value, unit]) => ({
    id: String(type),
    batch_id: 'batch-1',
    metric_type: type as 'monthly' | 'mom' | 'yoy' | 'ytd',
    period: '2025-03',
    value: value as number,
    unit: unit as '辆' | '%',
    base_period: '2025-02',
    base_value: 80000,
    status: 'calculated',
    reason: '',
  })),
}

function mountPanel(data: SalesDataset = dataset) {
  return mount(SalesDataPanel, {
    props: {
      taskId: 'task-1',
      status: 'created',
      reportMonth: '2025-03',
      dataset: data,
    },
  })
}

describe('sales data dashboard', () => {
  it('collects public sales data and shows collection provenance', async () => {
    const collect = vi.spyOn(api, 'collectSalesData').mockResolvedValue({
      ...dataset,
      collection: {
        mode: 'caam_crawl',
        collected_records: 4,
        warnings: [],
        sources: ['https://www.caam.org.cn/2025-03'],
        evidence_sources: [
          {
            title: '中汽协：新能源汽车购置税技术要求解读',
            url: 'https://www.caam.org.cn/article/2023/12/5236308.html',
            source_id: 'source-1',
            type: 'policy',
          },
        ],
      },
    })
    const wrapper = mountPanel({ batch: null, records: [], metrics: [] })
    const button = wrapper
      .findAll('button')
      .find((item) => item.text().includes('自动获取公开销量'))

    expect(button).toBeDefined()
    await button!.trigger('click')
    await flushPromises()

    expect(collect).toHaveBeenCalledWith('task-1')
    expect(wrapper.get('[role="status"]').text()).toContain('自动导入并完成指标计算')
    await wrapper.setProps({
      dataset: {
        ...dataset,
        collection: {
          mode: 'caam_crawl',
          collected_records: 4,
          warnings: [],
          sources: ['https://www.caam.org.cn/2025-03'],
          evidence_sources: [
            {
              title: '中汽协：新能源汽车购置税技术要求解读',
              url: 'https://www.caam.org.cn/article/2023/12/5236308.html',
              source_id: 'source-1',
              type: 'policy',
            },
          ],
        },
      },
    })
    expect(wrapper.get('.collection-info').text()).toContain('公开网页自动采集')
    expect(wrapper.get('.collection-info').text()).toContain('购置税技术要求解读')
    expect(wrapper.emitted('changed')).toHaveLength(1)
  })
  it('renders calculated metrics and an accessible trend chart', () => {
    const wrapper = mountPanel()

    expect(wrapper.find('.metric-grid').text()).toContain('120,000辆')
    expect(wrapper.find('.metric-grid').text()).toContain('50%')
    expect(wrapper.find('.metric-grid').text()).toContain('20%')
    expect(wrapper.find('.metric-grid').text()).toContain('290,000辆')
    expect(wrapper.find('svg[aria-label="月度销量趋势图"]').exists()).toBe(true)
    expect(wrapper.findAll('.trend-point')).toHaveLength(2)
  })

  it('renders domestic and export topic metrics with source links', () => {
    const wrapper = mountPanel({
      ...dataset,
      collection: {
        mode: 'caam_crawl',
        collected_records: 2,
        warnings: [],
        sources: ['https://example.com/2025-03'],
        topic_metrics: [
          {
            topic: 'domestic_sales',
            label: '国内销量',
            month: '2025-03',
            value: 882000,
            unit: '辆',
            source_url: 'https://example.com/domestic',
            published_at: '2025-04-08',
          },
          {
            topic: 'export_sales',
            label: '出口',
            month: '2025-03',
            value: 371000,
            unit: '辆',
            source_url: 'https://example.com/export',
            published_at: '2025-04-08',
          },
        ],
      },
    })

    expect(wrapper.text()).toContain('2 条国内与出口分项')
    expect(wrapper.text()).toContain('882,000')
    expect(wrapper.text()).toContain('371,000')
    expect(wrapper.get('a[href="https://example.com/export"]').text()).toBe('原始发布页')
  })

  it('shows row-level validation failures without fabricating metrics', () => {
    const wrapper = mountPanel({
      batch: {
        ...dataset.batch!,
        status: 'rejected',
        validation_errors: [{ row: 4, field: 'sales', message: '销量不能为负数' }],
      },
      records: [],
      metrics: [],
    })

    expect(wrapper.find('.validation-errors').text()).toContain('第 4 行')
    expect(wrapper.find('.validation-errors').text()).toContain('销量不能为负数')
    expect(wrapper.find('.metric-grid').exists()).toBe(false)
  })

  it('uploads CSV with browser-controlled multipart boundaries and refreshes', async () => {
    const upload = vi.spyOn(api, 'uploadSalesData').mockResolvedValue(dataset)
    const wrapper = mountPanel({ batch: null, records: [], metrics: [] })
    const file = new File(
      ['month,object,caliber,sales,unit,source_url,published_at'],
      'sales.csv',
      {
        type: 'text/csv',
      },
    )
    const input = wrapper.get('input[aria-label="上传销量数据"]')
    Object.defineProperty(input.element, 'files', { value: [file] })

    await input.trigger('change')
    await flushPromises()

    expect(upload).toHaveBeenCalledWith('task-1', file)
    expect(wrapper.emitted('changed')).toHaveLength(1)
  })
})

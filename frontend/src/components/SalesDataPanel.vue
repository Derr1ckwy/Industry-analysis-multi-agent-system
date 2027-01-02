<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { BarChart3, Download, FileSpreadsheet, Globe2, Upload } from 'lucide-vue-next'
import { api } from '../api'
import { canEditSources } from '../lib/presentation'
import type { SalesDataset, SalesMetric, TaskStatus } from '../types'

const props = defineProps<{
  taskId: string
  status: TaskStatus
  reportMonth: string | null
  dataset: SalesDataset
}>()
const emit = defineEmits<{ changed: []; busy: [value: boolean] }>()
const busy = ref(false)
const error = ref('')
const notice = ref('')
const mutable = computed(() => canEditSources(props.status))
const batch = computed(() => props.dataset.batch)
const metrics = computed(() => props.dataset.metrics)
const records = computed(() => props.dataset.records)
const topicMetrics = computed(() => props.dataset.collection?.topic_metrics ?? [])
const trend = computed(() =>
  records.value
    .filter((record) => !props.reportMonth || record.month <= props.reportMonth)
    .slice(-12),
)
const chart = computed(() => {
  const values = trend.value
  const maximum = Math.max(1, ...values.map((record) => record.sales_volume))
  const points = values.map((record, index) => ({
    record,
    x: values.length === 1 ? 360 : 50 + (index * 620) / (values.length - 1),
    y: 190 - (record.sales_volume / maximum) * 150,
  }))
  return { maximum, points, polyline: points.map((point) => `${point.x},${point.y}`).join(' ') }
})
const labels = { monthly: '当月销量', mom: '环比', yoy: '同比', ytd: '年内累计' }
watch(busy, (value) => emit('busy', value), { flush: 'sync' })

function metric(type: SalesMetric['metric_type']) {
  return metrics.value.find((item) => item.metric_type === type)
}
function formatNumber(value: number | null | undefined) {
  if (value == null) return '—'
  return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(value)
}
function formatMetric(item?: SalesMetric) {
  if (!item) return '待导入'
  if (item.status !== 'calculated' || item.value == null) return '不可计算'
  return `${formatNumber(item.value)}${item.unit}`
}
async function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  error.value = ''
  notice.value = ''
  if (!file.name.toLowerCase().endsWith('.csv')) {
    error.value = '请选择 UTF-8 CSV 销量数据文件。'
    input.value = ''
    return
  }
  if (file.size > 5 * 1024 * 1024) {
    error.value = '销量 CSV 不能超过 5 MiB。'
    input.value = ''
    return
  }
  busy.value = true
  try {
    await api.uploadSalesData(props.taskId, file)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '销量数据导入失败，请重试。'
  } finally {
    busy.value = false
    input.value = ''
    emit('changed')
  }
}
async function collectPublicSales() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    const result = await api.collectSalesData(props.taskId)
    const warnings = result.collection?.warnings.length || 0
    notice.value = warnings
      ? `已导入公开销量数据，${warnings} 个月份未获取，缺失原因已保留。`
      : '公开销量数据已自动导入并完成指标计算。'
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '公开销量数据获取失败，请重试。'
  } finally {
    busy.value = false
    emit('changed')
  }
}
function downloadTemplate() {
  const content = 'month,object,caliber,sales,unit,source_url,published_at\n'
  const url = URL.createObjectURL(new Blob(['﻿' + content], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = '新能源汽车销量数据导入模板.csv'
  link.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <section class="panel sales-data-panel" aria-label="销量数据与指标">
    <div class="panel-heading sales-heading">
      <div>
        <h2><BarChart3 :size="18" />销量数据与指标</h2>
        <p class="muted">同一批次固定统计对象和口径；缺失基期与不可计算原因明确展示。</p>
      </div>
      <span v-if="batch" class="tag" :class="batch.status === 'ready' ? 'green' : 'amber'">
        数据 V{{ batch.version }} · {{ batch.status === 'ready' ? '校验通过' : '校验未通过' }}
      </span>
    </div>
    <div v-if="mutable" class="sales-import">
      <label class="upload-zone" :class="{ disabled: busy }">
        <Upload :size="22" />
        <strong>{{ busy ? '正在校验销量数据…' : '导入销量 CSV' }}</strong>
        <span>UTF-8，单文件不超过 5 MiB；原始文件与批次版本将保存</span>
        <input
          type="file"
          accept=".csv,text/csv"
          :disabled="busy"
          aria-label="上传销量数据"
          @change="upload"
        />
      </label>
      <button class="button subtle compact template-button" type="button" @click="downloadTemplate">
        <Download :size="14" />下载 CSV 模板
      </button>
      <button
        class="button primary compact template-button"
        type="button"
        :disabled="busy"
        @click="collectPublicSales"
      >
        <Globe2 :size="14" />自动获取公开销量
      </button>
    </div>
    <div v-if="error" class="alert error" role="alert">{{ error }}</div>
    <div v-if="notice" class="alert success" role="status">{{ notice }}</div>
    <div v-if="dataset.collection" class="collection-info">
      <strong>{{
        dataset.collection.mode === 'caam_crawl' ? '公开网页自动采集' : '公开数据集导入'
      }}</strong>
      <span>本次写入 {{ dataset.collection.collected_records }} 条记录</span>
      <p v-if="dataset.collection.warnings.length" class="quality-warning">
        部分月份未能自动获取，已在对应指标中保留不可计算原因，请使用手动 CSV 补齐。
      </p>
      <details>
        <summary>查看采集来源与异常</summary>
        <ul>
          <li v-for="source in dataset.collection.sources" :key="source">
            <a :href="source" target="_blank" rel="noopener noreferrer">{{ source }}</a>
          </li>
          <li v-for="warning in dataset.collection.warnings" :key="warning">{{ warning }}</li>
        </ul>
      </details>
      <details v-if="dataset.collection.evidence_sources?.length">
        <summary>查看 {{ dataset.collection.evidence_sources.length }} 项补充公开证据</summary>
        <ul>
          <li v-for="item in dataset.collection.evidence_sources" :key="item.source_id">
            <a :href="item.url" target="_blank" rel="noopener noreferrer">{{ item.title }}</a>
          </li>
        </ul>
      </details>
    </div>
    <div v-if="!batch" class="empty-state sales-empty">
      <FileSpreadsheet :size="28" />
      <h3>先导入销量数据</h3>
      <p>需要报告月及用于同比、环比、累计计算的历史月份；缺失数据不会按零处理。</p>
    </div>
    <div v-else-if="batch.status === 'rejected'" class="validation-result">
      <h3>数据批次未通过校验</h3>
      <p>共读取 {{ batch.row_count }} 行。请按以下错误修正 CSV 后重新导入，旧批次会保留。</p>
      <ul class="validation-errors">
        <li v-for="(item, index) in batch.validation_errors" :key="index">
          <strong>{{ item.row > 0 ? `第 ${item.row} 行` : '文件' }} · {{ item.field }}</strong>
          {{ item.message }}
        </li>
      </ul>
    </div>
    <template v-else>
      <div class="sales-batch-meta">
        <span>{{ batch.original_filename }}</span>
        <span>{{ batch.row_count }} 条记录 · SHA-256 {{ batch.content_hash.slice(0, 12) }}…</span>
      </div>
      <div class="metric-grid">
        <article
          v-for="type in ['monthly', 'mom', 'yoy', 'ytd'] as const"
          :key="type"
          class="metric-card"
        >
          <span>{{ labels[type] }}</span>
          <strong>{{ formatMetric(metric(type)) }}</strong>
          <small v-if="metric(type)?.base_period">基期 {{ metric(type)?.base_period }}</small>
          <small v-else>{{ reportMonth }}</small>
          <p v-if="metric(type)?.reason">{{ metric(type)?.reason }}</p>
        </article>
      </div>
      <details v-if="topicMetrics.length" class="sales-records">
        <summary>查看 {{ topicMetrics.length }} 条国内与出口分项</summary>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>月份</th>
                <th>分项</th>
                <th>销量（辆）</th>
                <th>来源与发布时间</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in topicMetrics" :key="`${item.topic}:${item.month}`">
                <td>{{ item.month }}</td>
                <td>{{ item.label }}</td>
                <td>{{ formatNumber(item.value) }}</td>
                <td>
                  <a :href="item.source_url" target="_blank" rel="noopener noreferrer"
                    >原始发布页</a
                  >
                  · {{ item.published_at }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </details>
      <div v-if="trend.length" class="trend-section">
        <div class="section-title">
          <h3>月度销量趋势</h3>
          <span>单位：辆 · 最近 {{ trend.length }} 个数据月份</span>
        </div>
        <svg class="sales-chart" viewBox="0 0 720 240" role="img" aria-label="月度销量趋势图">
          <line
            v-for="y in [40, 115, 190]"
            :key="y"
            x1="50"
            :y1="y"
            x2="680"
            :y2="y"
            class="grid-line"
          />
          <text x="48" :y="36" text-anchor="end" class="axis-label">
            {{ formatNumber(chart.maximum) }}
          </text>
          <text x="48" :y="194" text-anchor="end" class="axis-label">0</text>
          <polyline v-if="chart.points.length > 1" :points="chart.polyline" class="trend-line" />
          <g v-for="point in chart.points" :key="point.record.id">
            <circle :cx="point.x" :cy="point.y" r="5" class="trend-point">
              <title>
                {{ point.record.month }}：{{ formatNumber(point.record.sales_volume) }} 辆
              </title>
            </circle>
            <text :x="point.x" y="220" text-anchor="middle" class="month-label">
              {{ point.record.month }}
            </text>
          </g>
        </svg>
      </div>
      <details class="sales-records">
        <summary>查看 {{ records.length }} 条原始销量记录</summary>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>月份</th>
                <th>销量（辆）</th>
                <th>原始值</th>
                <th>来源与发布时间</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="record in records" :key="record.id">
                <td>{{ record.month }}</td>
                <td>{{ formatNumber(record.sales_volume) }}</td>
                <td>{{ record.original_value }} {{ record.original_unit }}</td>
                <td>
                  <a :href="record.source_url" target="_blank" rel="noopener noreferrer"
                    >来源网址</a
                  >
                  · {{ record.published_at }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </details>
    </template>
  </section>
</template>

<style scoped>
.sales-data-panel {
  padding: 24px;
  margin-bottom: 22px;
}
.sales-heading {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
}
.sales-heading h2,
.section-title h3 {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 6px;
}
.sales-heading p {
  margin: 0;
}
.sales-import {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 18px;
}
.sales-import .upload-zone {
  flex: 1;
}
.template-button {
  flex: 0 0 auto;
}
.sales-empty {
  padding: 28px 12px;
}
.validation-result {
  margin-top: 18px;
}
.validation-errors {
  max-height: 220px;
  overflow: auto;
  padding-left: 20px;
}
.validation-errors li {
  margin: 8px 0;
  color: #9c3d35;
}
.sales-batch-meta {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin: 18px 0 12px;
  color: var(--muted);
  font-size: 12px;
}
.collection-info {
  margin: 14px 0;
  padding: 12px 14px;
  border: 1px solid #dce8df;
  border-radius: 6px;
  background: #f4f8f4;
  font-size: 12px;
}
.collection-info > strong {
  margin-right: 12px;
  color: #315f49;
}
.collection-info details {
  margin-top: 8px;
}
.collection-info li {
  margin: 6px 0;
  overflow-wrap: anywhere;
}
.collection-info a {
  color: #216a4a;
}
.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.metric-card {
  min-width: 0;
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: #f8faf8;
}
.metric-card > span {
  color: var(--muted);
  font-size: 12px;
}
.metric-card > strong {
  display: block;
  margin: 8px 0 4px;
  font-size: 22px;
  overflow-wrap: anywhere;
}
.metric-card small {
  color: var(--muted);
}
.metric-card p {
  margin: 8px 0 0;
  color: #8a5d24;
  font-size: 11px;
  line-height: 1.5;
}
.trend-section {
  margin-top: 24px;
}
.section-title {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: baseline;
}
.section-title span {
  color: var(--muted);
  font-size: 11px;
}
.sales-chart {
  display: block;
  width: 100%;
  height: auto;
  margin-top: 10px;
}
.grid-line {
  stroke: #dfe6e1;
  stroke-width: 1;
}
.trend-line {
  fill: none;
  stroke: #216a4a;
  stroke-width: 3;
  stroke-linejoin: round;
  stroke-linecap: round;
}
.trend-point {
  fill: #fff;
  stroke: #216a4a;
  stroke-width: 3;
}
.axis-label,
.month-label {
  fill: #64736a;
  font-size: 10px;
}
.sales-records {
  margin-top: 14px;
}
.sales-records summary {
  cursor: pointer;
  color: #315f49;
  font-weight: 600;
}
.sales-records table {
  width: 100%;
  margin-top: 12px;
  border-collapse: collapse;
  font-size: 12px;
}
.sales-records th,
.sales-records td {
  padding: 9px;
  text-align: left;
  border-bottom: 1px solid var(--border);
}
.sales-records a {
  color: #216a4a;
}
@media (max-width: 800px) {
  .metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .sales-import {
    align-items: stretch;
    flex-direction: column;
  }
}
@media (max-width: 520px) {
  .sales-data-panel {
    padding: 18px 14px;
  }
  .sales-heading {
    flex-direction: column;
  }
  .metric-card {
    padding: 12px;
  }
  .metric-card > strong {
    font-size: 18px;
  }
  .section-title {
    flex-direction: column;
  }
}
</style>

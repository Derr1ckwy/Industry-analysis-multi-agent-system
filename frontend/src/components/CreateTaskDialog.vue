<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { X, ArrowRight, CalendarDays } from 'lucide-vue-next'
import { api } from '../api'
const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: []; created: [id: string] }>()
const dialog = ref<HTMLDialogElement>()
const form = ref<HTMLFormElement>()
const busy = ref(false)
const error = ref('')
const reportMonth = ref('')
const topic = ref('')
const statisticalObject = ref('中国新能源汽车')
const statisticalCaliber = ref('批发销量（含出口）')
const goal = ref('')
const revisions = ref(2)
watch(
  () => props.open,
  async (value) => {
    await nextTick()
    if (value) {
      error.value = ''
      dialog.value?.showModal()
    } else dialog.value?.close()
  },
)
function close() {
  if (!busy.value) emit('close')
}
async function submit() {
  if (busy.value || !form.value?.reportValidity()) return
  busy.value = true
  error.value = ''
  try {
    const task = await api.create({
      topic: topic.value.trim(),
      report_month: reportMonth.value,
      statistical_object: statisticalObject.value.trim(),
      statistical_caliber: statisticalCaliber.value.trim(),
      research_goal: goal.value.trim(),
      audience: '研究助理',
      language: 'zh-CN',
      report_length: 5000,
      time_range: reportMonth.value,
      custom_outline: [],
      max_revisions: revisions.value,
    })
    reportMonth.value = ''
    topic.value = ''
    goal.value = ''
    emit('created', task.id)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '创建失败，请重试。'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <dialog
    ref="dialog"
    class="create-dialog"
    aria-labelledby="create-title"
    @cancel.prevent="close"
    @click="
      (event) => {
        if (event.target === dialog) close()
      }
    "
  >
    <div class="dialog-header">
      <div>
        <div class="eyebrow"><CalendarDays :size="14" /> MONTHLY SALES REPORT</div>
        <h2 id="create-title">新建月度销量分析</h2>
        <p>固定统计范围，再让每一项数字有据可查。</p>
      </div>
      <button class="icon-button" aria-label="关闭新建任务" :disabled="busy" @click="close">
        <X :size="20" />
      </button>
    </div>
    <form ref="form" @submit.prevent="submit">
      <div v-if="error" class="alert error" role="alert">{{ error }}</div>
      <div class="form-grid">
        <label class="field"
          >报告月份 <span class="required">*</span
          ><input v-model="reportMonth" type="month" required autofocus
        /></label>
        <label class="field"
          >统计对象 <span class="required">*</span
          ><input v-model="statisticalObject" required minlength="2" maxlength="100"
        /></label>
      </div>
      <label class="field"
        >报告标题（可选）<input
          v-model="topic"
          maxlength="200"
          placeholder="留空时按月份和统计对象自动生成"
      /></label>
      <label class="field"
        >统计口径 <span class="required">*</span
        ><input
          v-model="statisticalCaliber"
          required
          minlength="2"
          maxlength="100"
          placeholder="例如：批发销量（含出口）"
      /></label>
      <label class="field"
        >研究说明<textarea
          v-model="goal"
          maxlength="2000"
          rows="3"
          placeholder="例如：核对当月销量、同比、环比及年内累计，说明数据局限。"
        ></textarea>
      </label>
      <label class="field"
        >AI 最大修订次数<input v-model.number="revisions" type="number" min="0" max="10" required
      /></label>
      <div class="dialog-footer">
        <span>创建后导入同口径 CSV 和解释性资料</span
        ><button class="button primary" :disabled="busy">
          {{ busy ? '创建中…' : '创建分析任务' }}<ArrowRight :size="16" />
        </button>
      </div>
    </form>
  </dialog>
</template>

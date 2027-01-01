<script setup lang="ts">
import type { TaskStatus } from '../types'
import { statusLabels } from '../lib/presentation'
defineProps<{ status: TaskStatus }>()
</script>

<template>
  <span class="status-badge" :class="`status-${status}`"><i></i>{{ statusLabels[status] }}</span>
</template>

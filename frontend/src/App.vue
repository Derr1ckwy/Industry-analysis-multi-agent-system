<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import {
  BookOpen,
  Layers3,
  LayoutDashboard,
  ArrowUpRight,
  CircleHelp,
  PanelLeftClose,
} from 'lucide-vue-next'
import { request } from './api'
const route = useRoute()
const health = ref('检查连接中')
const healthy = ref(false)
onMounted(async () => {
  try {
    await request('/health')
    health.value = '研究服务已连接'
    healthy.value = true
  } catch {
    health.value = '研究服务未连接'
  }
})
</script>

<template>
  <div class="app-shell">
    <aside class="sidebar">
      <RouterLink to="/" class="brand"
        ><span class="brand-icon"><Layers3 :size="23" /></span
        ><span>销量研析<span class="brand-en">NEV SALES STUDIO</span></span></RouterLink
      >
      <div class="workspace-label">本地销量分析空间 <PanelLeftClose :size="14" /></div>
      <nav aria-label="主导航">
        <RouterLink to="/" class="nav-item active"
          ><LayoutDashboard :size="18" />销量任务</RouterLink
        >
        <div class="nav-caption">研究流程</div>
        <div class="workflow-guide"><span>01</span> 导入销量与证据</div>
        <div class="workflow-guide"><span>02</span> 指标计算与报告生成</div>
        <div class="workflow-guide"><span>03</span> 人工审核与发布</div>
      </nav>
      <div class="sidebar-note">
        <BookOpen :size="20" /><strong>让每一项数字可追溯</strong>
        <p>从原始销量到月报，保留数据批次、指标、证据与版本。</p>
      </div>
      <p class="help-link"><CircleHelp :size="16" /> 本地单用户销量分析工作台</p>
      <div class="profile">
        <span class="avatar">研</span>
        <div><strong>研究员</strong><small>毕业设计 · 独立工作区</small></div>
        <ArrowUpRight :size="16" />
      </div>
    </aside>
    <div class="main-shell">
      <header class="topbar">
        <span
          >工作空间 <span class="breadcrumb-divider">/</span>
          {{ route.path === '/' ? '销量任务' : '月报工作台' }}</span
        ><span class="service-indicator" :class="{ healthy }"><i></i>{{ health }}</span>
      </header>
      <main><RouterView /></main>
      <footer class="page-footer">
        <span>销量研析 · 新能源汽车销量分析报告生成系统</span><span>证据驱动 · 人机协同</span>
      </footer>
    </div>
  </div>
</template>

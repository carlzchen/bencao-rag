<script setup>
import { ref, onMounted, onBeforeUnmount } from 'vue'
import SealMark from './components/SealMark.vue'
import * as api from './api'

// 鹰眼：全站告警提示条，有未处理告警时在页面顶部常驻提示
const alertStats = ref(null)
let alertTimer = null
async function pollAlerts() {
  try { alertStats.value = await api.alertStats() } catch { alertStats.value = null }
}
onMounted(() => { pollAlerts(); alertTimer = setInterval(pollAlerts, 15000) })
onBeforeUnmount(() => clearInterval(alertTimer))

const nav = [
  { path: '/', cn: '寻药', sub: '混合检索' },
  { path: '/bencao', cn: '图鉴', sub: '中药百科' },
  { path: '/ingest', cn: '采药', sub: '数据入库' },
  { path: '/graph', cn: '经络', sub: '知识图谱' },
  { path: '/evaluate', cn: '校勘', sub: '检索评估' },
  { path: '/courier', cn: '驿传', sub: '消息队列' },
  { path: '/cabinet', cn: '药柜', sub: '多级缓存' },
  { path: '/eagle', cn: '鹰眼', sub: '监控告警' },
]
</script>

<template>
  <RouterLink v-if="alertStats?.active_total" to="/eagle" class="alert-banner" :class="{ fatal: alertStats.fatal > 0 }">
    <span class="alert-banner-tag">{{ alertStats.fatal > 0 ? '致命' : '严重' }}</span>
    鹰眼监控：RAG 项目当前有 <b>{{ alertStats.active_total }}</b> 条未处理告警
    （致命 {{ alertStats.fatal }} · 严重 {{ alertStats.severe }}），已通知接口人 —— 点此查看详情 →
  </RouterLink>

  <header class="masthead">
    <div class="container masthead-inner">
      <RouterLink to="/" class="brand">
        <SealMark :size="62" />
        <div class="brand-text">
          <h1>本草智库</h1>
          <p>中药材智能检索 · 知识图谱 · 驿传通知</p>
        </div>
      </RouterLink>
      <blockquote class="motto">神农尝百草之滋味，<br />一日而遇七十毒。</blockquote>
    </div>
    <nav class="container nav">
      <RouterLink v-for="n in nav" :key="n.path" :to="n.path" class="nav-item" exact-active-class="on">
        <span class="nav-cn">{{ n.cn }}</span>
        <span class="nav-sub">{{ n.sub }}</span>
      </RouterLink>
    </nav>
    <!-- 远山：三层淡墨；朱日单独绘制，避免随 SVG 非等比拉伸成椭圆 -->
    <span class="sun" aria-hidden="true"></span>
    <svg class="mountains" viewBox="0 0 1200 120" preserveAspectRatio="none" aria-hidden="true">
      <path d="M0 90C120 60 200 70 300 55S480 30 600 58 820 40 940 62 1100 45 1200 70V120H0Z" fill="#2A2521" opacity=".05" />
      <path d="M0 104C150 80 260 95 380 78S560 70 700 88 900 72 1040 90 1150 85 1200 95V120H0Z" fill="#2A2521" opacity=".08" />
      <path d="M0 114C200 100 350 112 520 102S800 96 980 108 1120 104 1200 110V120H0Z" fill="#2A2521" opacity=".11" />
    </svg>
  </header>

  <main class="container main">
    <RouterView v-slot="{ Component }">
      <Transition name="ink" mode="out-in">
        <component :is="Component" />
      </Transition>
    </RouterView>
  </main>

  <footer class="colophon">
    <div class="fret"></div>
    <p>以数据续本草 · Dense + Sparse + RRF + Rerank · Milvus · MySQL · Neo4j · Kafka · Redis</p>
  </footer>
</template>

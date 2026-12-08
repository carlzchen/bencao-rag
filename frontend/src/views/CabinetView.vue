<script setup>
import { ref, computed, onMounted } from 'vue'
import * as api from '../api'
import SectionHead from '../components/SectionHead.vue'

const HERBS = ['当归', '黄芪', '甘草', '人参', '白术', '茯苓', '川芎', '熟地', '白芍', '柴胡', '陈皮', '半夏',
  '薄荷', '银花', '连翘', '黄连', '黄芩', '桂枝', '麻黄', '杏仁', '枸杞', '菊花', '丹参', '三七']
const HIT = {
  L1: { t: '屉中取药', cls: 'jade' },
  L2: { t: '柜中取药', cls: 'indigo' },
  MISS: { t: '现采现煎', cls: '' },
}
// 如实标注：浏览器 / CDN / Nginx 三层本项目尚未启用
const LADDER = [
  { lv: '一', name: '浏览器缓存', desc: '静态资源 Cache-Control，零毫秒', on: false, note: '未启用' },
  { lv: '二', name: 'CDN 缓存', desc: '就近节点分发，本地部署未接入', on: false, note: '未启用' },
  { lv: '三', name: 'Nginx 网关缓存', desc: '反向代理层保护热点接口', on: false, note: '未启用' },
  { lv: '四', name: '进程内缓存 · 抽屉', desc: 'TTLCache，微秒级，进程重启即清空', on: true, note: '已启用' },
  { lv: '五', name: 'Redis 缓存 · 库房', desc: '多进程共享，TTL 到期自动失效', on: true, note: '已启用' },
  { lv: '六', name: '源头 · 现采现煎', desc: 'BGE-M3 向量 + Milvus + MySQL + 精排', on: true, note: '数据源' },
]
const redisUiUrl = `${location.protocol}//${location.hostname}:8081`

const stats = ref(null)
const error = ref('')
const benchQuery = ref('清热解毒的草药有哪些')
const bench = ref([])
const running = ref(false)
const current = ref(0)

const filled = computed(() => Math.min(stats.value?.l1?.size || 0, HERBS.length))
const maxMs = computed(() => Math.max(...bench.value.map((b) => b.server), 1))
// 对数刻度：14 秒与 0.2 毫秒差五个数量级，线性刻度下命中缓存的条会细到看不见
const width = (ms) => {
  const lo = Math.log10(0.05)
  const hi = Math.log10(Math.max(maxMs.value, 1))
  return `${Math.max(((Math.log10(Math.max(ms, 0.05)) - lo) / (hi - lo)) * 100, 1.5)}%`
}
const speedup = computed(() => {
  const b = bench.value
  return b.length < 2 ? null : b[0].server / Math.max(b[b.length - 1].server, 0.01)
})
const fmtMs = (ms) => (ms < 1 ? `${ms.toFixed(2)} 毫秒` : ms < 1000 ? `${Math.round(ms)} 毫秒` : `${(ms / 1000).toFixed(2)} 秒`)
const fmtX = (x) => (x >= 10000 ? `${(x / 10000).toFixed(1)} 万` : x >= 100 ? Math.round(x).toLocaleString('zh-CN') : x.toFixed(1))

async function refresh() {
  try {
    stats.value = await api.cacheStats()
  } catch (e) {
    error.value = e.message
  }
}

async function runBench() {
  if (!benchQuery.value.trim()) return
  running.value = true
  bench.value = []
  error.value = ''
  try {
    for (let i = 1; i <= 3; i++) {
      current.value = i
      const r = await api.search(benchQuery.value, false, 5)
      bench.value.push({ round: i, server: r.timing_ms, hit: r.cache_hit })
      await refresh()
    }
  } catch (e) {
    error.value = e.message
  } finally {
    running.value = false
    current.value = 0
  }
}

onMounted(refresh)
</script>

<template>
  <section>
    <SectionHead mark="药柜" title="百子药柜" desc="常用之药存于抽屉，次常用者藏于库房，皆无方才现采现煎——检索结果亦如此分层缓存。">
      <button class="btn ghost small" @click="refresh">清 点</button>
      <a class="link-out" :href="redisUiUrl" target="_blank" rel="noopener">Redis 管理台 ↗</a>
    </SectionHead>

    <p v-if="error" class="notice error">{{ error }}</p>

    <div class="cabinet-wrap">
      <div class="paper-card">
        <h3 class="card-title">一级 · 抽屉 <span class="seal small jade">进程内 TTLCache</span></h3>
        <div class="cabinet">
          <div v-for="(h, i) in HERBS" :key="h" class="drawer" :class="{ filled: i < filled }"><span class="drawer-label">{{ h }}</span></div>
        </div>
        <div class="stats" style="margin-top: 14px">
          <div class="stat"><div class="stat-num jade">{{ stats?.l1?.size ?? '—' }}</div><div class="stat-label">已藏条目</div></div>
          <div class="stat"><div class="stat-num">{{ stats?.l1?.maxsize ?? '—' }}</div><div class="stat-label">抽屉容量</div></div>
          <div class="stat"><div class="stat-num">{{ stats?.l1 ? Math.round(stats.l1.ttl_seconds / 60) + ' 分' : '—' }}</div><div class="stat-label">存放时限</div></div>
        </div>
        <p class="muted" style="margin: 6px 0 0; font-size: 12px">点亮的抽屉数 = 进程内已缓存的检索条数（示意图最多点亮 {{ HERBS.length }} 格）。</p>
      </div>

      <div class="paper-card">
        <h3 class="card-title">二级 · 库房 <span class="seal small indigo">Redis</span></h3>
        <div class="stats">
          <div class="stat">
            <span class="seal" :class="stats?.l2_redis?.connected ? 'jade' : ''">{{ stats?.l2_redis?.connected ? '库房开启' : '库房未通' }}</span>
            <div class="stat-label">连接状态</div>
          </div>
          <div class="stat"><div class="stat-num indigo">{{ stats?.l2_redis?.keys ?? '—' }}</div><div class="stat-label">库存键数</div></div>
        </div>
        <div class="fret"></div>
        <h3 class="card-title">六层缓存图谱</h3>
        <ol class="ladder">
          <li v-for="s in LADDER" :key="s.lv" class="ladder-step" :class="{ on: s.on }">
            <span class="lv">{{ s.lv }}</span>
            <div><h5>{{ s.name }}</h5><p>{{ s.desc }}</p></div>
            <span class="seal small" :class="s.on ? 'jade' : 'ink'">{{ s.note }}</span>
          </li>
        </ol>
      </div>
    </div>

    <div class="paper-card">
      <h3 class="card-title">试药 · 缓存对比</h3>
      <div class="row">
        <input v-model="benchQuery" class="brush-input" placeholder="换一个没问过的问题，差别更明显" @keyup.enter="runBench" />
        <button class="btn" :disabled="running" @click="runBench">{{ running ? `第 ${current} 试…` : '连试三次' }}</button>
      </div>
      <p class="muted" style="margin: 8px 0 0; font-size: 12px">同一问题连续检索三次（不开精排）：首次未命中需真实计算，其后应从抽屉直接取出。</p>

      <div v-if="bench.length" style="margin-top: 14px">
        <div v-for="b in bench" :key="b.round" class="bench-row">
          <span class="kai">第 {{ b.round }} 试</span>
          <span class="bench-track"><i class="bench-fill" :class="b.hit" :style="{ width: width(b.server) }"></i></span>
          <span class="kai" style="font-size: 16px">{{ fmtMs(b.server) }}</span>
          <span class="seal small" :class="HIT[b.hit]?.cls">{{ HIT[b.hit]?.t }}</span>
        </div>
        <p class="muted" style="font-size: 12px">条长按对数刻度绘制。</p>
        <div v-if="speedup && bench.length === 3" class="row" style="margin-top: 6px">
          <span class="speedup">{{ fmtX(speedup) }} 倍</span>
          <span class="muted">末次相较首次的提速（服务端耗时）</span>
        </div>
      </div>
    </div>
  </section>
</template>

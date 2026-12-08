<script setup>
import { ref, computed } from 'vue'
import * as api from '../api'
import SectionHead from '../components/SectionHead.vue'
import InkLoader from '../components/InkLoader.vue'

const W = 900
const herbA = ref('入地老鼠')
const herbB = ref('薄荷')
const loading = ref(false)
const building = ref(false)
const error = ref('')
const buildMsg = ref('')
const result = ref(null)

// 三列布局：甲独有 | 共通 | 乙独有，两味药材分居左右
const layout = computed(() => {
  const r = result.value
  if (!r) return null
  const common = r.common_effects || []
  const onlyA = (r.effects_a || []).filter((e) => !common.includes(e)).slice(0, 8)
  const onlyB = (r.effects_b || []).filter((e) => !common.includes(e)).slice(0, 8)
  const rows = Math.max(common.length, onlyA.length, onlyB.length, 3)
  const H = rows * 50 + 80
  const col = (items, x) => items.map((t, i) => ({
    t, x, y: 60 + ((H - 80) / items.length) * (i + 0.5), w: Math.max(t.length * 14 + 28, 64),
  }))
  return {
    H,
    a: { x: 90, y: H / 2 + 10, name: r.herb_a },
    b: { x: W - 90, y: H / 2 + 10, name: r.herb_b },
    onlyA: col(onlyA, 285),
    common: col(common, W / 2),
    onlyB: col(onlyB, W - 285),
  }
})

const curve = (x1, y1, x2, y2) => {
  const mx = (x1 + x2) / 2
  return `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`
}

async function build() {
  building.value = true
  error.value = ''
  buildMsg.value = ''
  try {
    const r = await api.graphBuild()
    buildMsg.value = `经络已重绘：共梳理 ${r.herbs_processed} 味药材。`
  } catch (e) {
    error.value = e.message
  } finally {
    building.value = false
  }
}

async function query() {
  loading.value = true
  error.value = ''
  result.value = null
  try {
    result.value = await api.graphQuery(herbA.value, herbB.value)
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <section>
    <SectionHead mark="经络" title="药性经络图" desc="以 Neo4j 构建 (:Herb)-[:HAS_EFFECT]->(:Effect) 知识图谱，经多跳推演两味药材的共通功效。">
      <button class="btn ghost small" :disabled="building" @click="build">{{ building ? '重绘中…' : '重绘经络' }}</button>
    </SectionHead>

    <div class="paper-card">
      <div class="row">
        <input v-model="herbA" class="brush-input" placeholder="药材甲" @keyup.enter="query" />
        <span class="kai" style="font-size: 22px; color: var(--cinnabar)">与</span>
        <input v-model="herbB" class="brush-input" placeholder="药材乙" @keyup.enter="query" />
        <button class="btn" :disabled="loading" @click="query">推 演</button>
      </div>
      <p class="muted" style="margin: 10px 0 0; font-size: 13px">多跳路径：甲 ─[HAS_EFFECT]→ 功效 ←[HAS_EFFECT]─ 乙</p>
      <p v-if="buildMsg" class="notice jade">{{ buildMsg }}</p>
      <p v-if="error" class="notice error">
        {{ error }}<br />
        <span style="font-size: 12px">提示：需先执行 docker compose --profile graph up -d 启动 Neo4j，再点「重绘经络」。</span>
      </p>
    </div>

    <InkLoader v-if="loading" text="正在推演经络…" />

    <div v-if="layout && !loading" class="paper-card">
      <h3 class="card-title">
        {{ result.herb_a }} · {{ result.herb_b }} 共通之效
        <span class="seal" :class="result.common_effects.length ? '' : 'ink'">
          {{ result.common_effects.length ? `交汇 ${result.common_effects.length} 效` : '未见交汇' }}
        </span>
      </h3>

      <svg class="graph-svg" :viewBox="`0 0 ${W} ${layout.H}`">
        <text class="g-col-title" x="285" y="26">{{ result.herb_a }} 独有</text>
        <text class="g-col-title" :x="W / 2" y="26" style="fill: var(--cinnabar)">共通功效</text>
        <text class="g-col-title" :x="W - 285" y="26">{{ result.herb_b }} 独有</text>

        <path v-for="n in layout.onlyA" :key="'ea' + n.t" class="g-edge" :d="curve(layout.a.x + 48, layout.a.y, n.x - n.w / 2, n.y)" />
        <path v-for="n in layout.onlyB" :key="'eb' + n.t" class="g-edge" :d="curve(layout.b.x - 48, layout.b.y, n.x + n.w / 2, n.y)" />
        <template v-for="n in layout.common" :key="'ec' + n.t">
          <path class="g-edge hot" :d="curve(layout.a.x + 48, layout.a.y, n.x - n.w / 2 - 4, n.y)" />
          <path class="g-edge hot" :d="curve(layout.b.x - 48, layout.b.y, n.x + n.w / 2 + 4, n.y)" />
        </template>

        <g v-for="n in [...layout.onlyA, ...layout.onlyB]" :key="'n' + n.x + n.t" class="g-eff">
          <rect :x="n.x - n.w / 2" :y="n.y - 15" :width="n.w" height="30" rx="15" />
          <text :x="n.x" :y="n.y">{{ n.t }}</text>
        </g>
        <g v-for="n in layout.common" :key="'c' + n.t" class="g-eff hot">
          <rect :x="n.x - n.w / 2 - 4" :y="n.y - 17" :width="n.w + 8" height="34" rx="4" />
          <text :x="n.x" :y="n.y">{{ n.t }}</text>
        </g>
        <g v-for="h in [layout.a, layout.b]" :key="h.x" class="g-herb">
          <circle class="ring" :cx="h.x" :cy="h.y" r="58" />
          <circle :cx="h.x" :cy="h.y" r="48" />
          <text :x="h.x" :y="h.y" :style="{ fontSize: (h.name?.length > 4 ? 14 : 18) + 'px' }">{{ h.name }}</text>
        </g>
      </svg>

      <div class="legend">
        <span><i class="herb"></i>药材</span>
        <span><i class="hot"></i>共通功效（多跳交汇点）</span>
        <span><i></i>独有功效（各列最多显示 8 项）</span>
      </div>
      <p v-if="!result.common_effects.length" class="notice">两味药材在图谱中暂无共通功效——不编造结论，可核对入库字段或换一对药材。</p>

      <div class="fret"></div>
      <table class="ledger">
        <tr><th></th><th>{{ result.herb_a }}</th><th>{{ result.herb_b }}</th></tr>
        <tr>
          <td class="kai">功效</td>
          <td>{{ result.effects_a.join('、') || '（无）' }}</td>
          <td>{{ result.effects_b.join('、') || '（无）' }}</td>
        </tr>
      </table>
    </div>
  </section>
</template>

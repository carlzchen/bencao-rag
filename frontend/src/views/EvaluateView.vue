<script setup>
import { ref, computed } from 'vue'
import * as api from '../api'
import SectionHead from '../components/SectionHead.vue'
import InkLoader from '../components/InkLoader.vue'

const METRICS = [
  { key: 'hit_rate', cn: '命中率', en: 'Hit Rate@K', desc: '前 K 条中至少命中一个相关药材的查询占比', pct: true },
  { key: 'recall', cn: '召回率', en: 'Recall@K', desc: '应召回的药材中，出现在前 K 条的比例', pct: true },
  { key: 'ndcg', cn: '排序质量', en: 'nDCG@K', desc: '相关药材排得越靠前，得分越高', pct: false },
]

const dataset = ref('sample_eval.json')
const topK = ref(5)
const loading = ref(false)
const error = ref('')
const report = ref(null)

const rows = computed(() => {
  const v = report.value?.variants
  if (!v) return []
  return METRICS.map((m) => ({ ...m, rrf: v.rrf?.[m.key] ?? 0, rerank: v.rrf_rerank?.[m.key] ?? 0 }))
})
const fmt = (v, pct) => (pct ? `${(v * 100).toFixed(1)}%` : v.toFixed(3))

async function run() {
  loading.value = true
  error.value = ''
  report.value = null
  try {
    report.value = await api.runEvaluation(dataset.value, topK.value)
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <section>
    <SectionHead mark="校勘" title="检索校勘" desc="以标注测试集真实运行检索，计算命中率、召回率与排序质量，对比「粗排」与「粗排 + 精排」。" />

    <div class="paper-card">
      <div class="row" style="align-items: flex-end">
        <label class="field" style="flex: 1">测试集<input v-model="dataset" class="input" /></label>
        <label class="field" style="width: 100px">K 值<input v-model.number="topK" type="number" min="1" max="20" class="input" /></label>
        <button class="btn" :disabled="loading" @click="run">开始校勘</button>
      </div>
      <p v-if="error" class="notice error">{{ error }}</p>
    </div>

    <InkLoader v-if="loading" text="逐条校勘中…" hint="每条查询都会真实运行粗排与精排两遍，请耐心等候。" />

    <template v-if="report && !loading">
      <div class="paper-card">
        <h3 class="card-title">校勘总评 <span class="seal">共 {{ report.per_query.length }} 问</span></h3>
        <p class="muted" style="margin-top: -6px; font-size: 13px">{{ report.run_at }} · {{ report.version.embedding_model }} / {{ report.version.rerank_model }}</p>
        <div v-for="m in rows" :key="m.key" class="metric-row">
          <div class="metric-name">{{ m.cn }}<small>{{ m.en }}</small></div>
          <div>
            <div class="bar-line"><span>粗排 RRF</span><span class="bar-track"><i class="bar-fill" :style="{ width: m.rrf * 100 + '%' }"></i></span><span class="bar-val">{{ fmt(m.rrf, m.pct) }}</span></div>
            <div class="bar-line"><span>粗排 + 精排</span><span class="bar-track"><i class="bar-fill rerank" :style="{ width: m.rerank * 100 + '%' }"></i></span><span class="bar-val">{{ fmt(m.rerank, m.pct) }}</span></div>
            <p class="muted" style="margin: 2px 0 0; font-size: 12px">{{ m.desc }}</p>
          </div>
        </div>
      </div>

      <div class="paper-card">
        <h3 class="card-title">逐问明细</h3>
        <div class="table-wrap">
          <table class="ledger">
            <tr><th>问</th><th>粗排前 {{ topK }}</th><th>命中</th><th>召回</th><th>nDCG</th><th>精排命中</th></tr>
            <tr v-for="q in report.per_query" :key="q.id">
              <td><span class="muted">{{ q.id }}</span> {{ q.query }}</td>
              <td style="font-size: 13px">{{ q.results.rrf.top_names.join('、') }}</td>
              <td><span class="seal small" :class="q.results.rrf.hit ? 'jade' : ''">{{ q.results.rrf.hit ? '中' : '失' }}</span></td>
              <td>{{ (q.results.rrf.recall * 100).toFixed(0) }}%</td>
              <td>{{ q.results.rrf.ndcg.toFixed(3) }}</td>
              <td><span class="seal small" :class="q.results.rrf_rerank.hit ? 'jade' : ''">{{ q.results.rrf_rerank.hit ? '中' : '失' }}</span></td>
            </tr>
          </table>
        </div>
      </div>

      <div v-if="report.fail_cases.length" class="paper-card">
        <h3 class="card-title">未中之问</h3>
        <div class="logs-scroll">
          <div v-for="f in report.fail_cases" :key="f.id"><b>{{ f.id }}</b>{{ f.query }} — 粗排给出：{{ f.rrf_top.join('、') }}</div>
        </div>
      </div>
    </template>
  </section>
</template>

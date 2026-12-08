<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as api from '../api'
import SectionHead from '../components/SectionHead.vue'
import InkLoader from '../components/InkLoader.vue'
import { renderMarkdown } from '../utils/markdown'

const NUMS = ['壹', '贰', '叁', '肆', '伍', '陆', '柒', '捌', '玖', '拾']
const EXAMPLES = ['哪些中药可以除痰火？', '入地老鼠有什么功效？', '清热解毒的草药有哪些', '治疗咳嗽的中药']
const CACHE = {
  L1: { text: '屉中取药', sub: '一级缓存 · 进程内', cls: 'jade' },
  L2: { text: '柜中取药', sub: '二级缓存 · Redis', cls: 'indigo' },
  MISS: { text: '现采现煎', sub: '未命中 · 实时检索', cls: '' },
}

const route = useRoute()
const router = useRouter()
const query = ref('哪些中药可以除痰火？')
const rerank = ref(route.query.rerank !== '0')
const loading = ref(false)
const error = ref('')
const result = ref(null)
const elapsed = ref(0)
const preview = ref(null)
let controller = null
let timer = null

// ---- 药师按语：DeepSeek 据检索结果润色整理 ----
const answer = ref('')
const answering = ref(false)
const answerError = ref('')
const answerCache = ref(null)
let answerCtrl = null

const maxScore = computed(() => Math.max(...(result.value?.results || []).map((r) => r.score), 1e-9))
const cache = computed(() => CACHE[result.value?.cache_hit] || null)
const answerHtml = computed(() => {
  const html = renderMarkdown(answer.value)
  // 流式书写时把光标放进最后一段末尾
  return answering.value ? html.replace(/<\/(p|li|h4)>(<\/ul>)?$/, '<span class="brush-cursor"></span></$1>$2') : html
})

// "甘草图片_甘草的功效与作用" -> "甘草"
function cleanName(name = '') {
  const n = name.split(/[_（(]/)[0].replace(/(图片|的功效与作用|功效与作用|的功效|的作用).*$/, '')
  return n || name
}

// 去掉 markdown 标题行与站点版权尾巴，合并多余空行
function cleanSnippet(t = '') {
  return t
    .replace(/本文解释权归[\s\S]*$/, '')
    .split('\n').filter((l) => !/^\s*#/.test(l)).join('\n')
    .replace(/\n{2,}/g, '\n').trim()
}

function fmtMs(ms) {
  if (ms == null) return '—'
  if (ms < 1) return `${ms.toFixed(2)} 毫秒`
  if (ms < 1000) return `${Math.round(ms)} 毫秒`
  return `${(ms / 1000).toFixed(1)} 秒`
}

async function polish({ fresh = false } = {}) {
  answerCtrl?.abort()
  answer.value = ''
  answerError.value = ''
  answerCache.value = null
  const ids = (result.value?.results || []).map((r) => r.id).filter(Boolean)
  if (!ids.length) return
  answerCtrl = new AbortController()
  answering.value = true
  try {
    const { cache: hit } = await api.streamAnswer(result.value.query, ids, (d) => { answer.value += d }, { signal: answerCtrl.signal, fresh })
    answerCache.value = hit
  } catch (e) {
    if (e.name !== 'AbortError') answerError.value = e.message
  } finally {
    answering.value = false
    answerCtrl = null
  }
}

function onAnswerClick(e) {
  const el = e.target.closest?.('.cite')
  if (!el) return
  document.getElementById(`herb-${NUMS.indexOf(el.textContent.trim())}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

async function run(q) {
  if (q) query.value = q
  if (!query.value.trim() || loading.value) return
  router.replace({ query: { q: query.value, ...(rerank.value ? {} : { rerank: '0' }) } })
  answerCtrl?.abort()
  answer.value = ''
  answerError.value = ''
  controller = new AbortController()
  loading.value = true
  error.value = ''
  elapsed.value = 0
  const t0 = performance.now()
  timer = setInterval(() => { elapsed.value = (performance.now() - t0) / 1000 }, 200)
  try {
    result.value = await api.search(query.value, rerank.value, 5, controller.signal)
  } catch (e) {
    error.value = e.name === 'AbortError' ? '已停止本次检索。' : e.message
  } finally {
    clearInterval(timer)
    loading.value = false
    controller = null
  }
  if (!error.value && result.value?.results?.length) polish()
}

onMounted(() => {
  const q = route.query.q
  if (typeof q === 'string' && q.trim()) run(q)
})

onBeforeUnmount(() => {
  controller?.abort()
  answerCtrl?.abort()
  clearInterval(timer)
})
</script>

<template>
  <section>
    <SectionHead mark="寻药" title="问药于典" desc="稠密向量 · 稀疏向量 · RRF 粗排 · 交叉编码精排，寻出最相契的五味药材，再由 AI 药师据资料整理成答复。" />

    <div class="paper-card search-box">
      <div class="ask">
        <span class="ask-label">问</span>
        <input v-model="query" class="brush-input" placeholder="以白话问之，如：哪些中药可以除痰火？" @keyup.enter="run()" />
        <button v-if="!loading" class="btn" @click="run()">寻 药</button>
        <button v-else class="btn ghost" @click="controller?.abort()">止 步</button>
      </div>
      <div class="ask-foot">
        <div class="chips">
          <span class="chip-label">试问：</span>
          <button v-for="ex in EXAMPLES" :key="ex" class="chip" :disabled="loading" @click="run(ex)">{{ ex }}</button>
        </div>
        <label class="toggle">
          <input v-model="rerank" type="checkbox" /><span class="toggle-box"></span>精排 · Reranker
        </label>
      </div>
    </div>

    <InkLoader
      v-if="loading"
      :text="`正在翻检药典… 已用 ${elapsed.toFixed(1)} 秒`"
      hint="初次检索需唤醒向量模型，纯 CPU 推理约需数十秒；再问同一问题将从药柜直接取出。"
    />
    <p v-if="error" class="notice error">{{ error }}</p>

    <template v-if="result && !loading">
      <div v-if="answering || answer || answerError" class="paper-card answer-card">
        <h3 class="card-title">
          药师按语
          <span class="seal small indigo">DeepSeek 整理</span>
          <span v-if="answerCache && answerCache !== 'MISS'" class="seal small jade">取自药柜</span>
          <span class="spacer"></span>
          <button v-if="answering" class="btn ghost small" @click="answerCtrl?.abort()">停 笔</button>
          <button v-else class="btn ghost small" @click="polish({ fresh: true })">重新整理</button>
        </h3>
        <p class="muted answer-sub">据下方五味药材的资料润色整理，点击出处编号可跳到对应药笺。内容仅供学习参考，用药请遵医嘱。</p>
        <p v-if="answering && !answer" class="kai muted">研墨中…</p>
        <div class="answer-body" @click="onAnswerClick" v-html="answerHtml"></div>
        <p v-if="answerError" class="notice error">按语生成失败：{{ answerError }}</p>
      </div>

      <div class="paper-card">
        <div class="stats">
          <div class="stat"><div class="stat-num">{{ fmtMs(result.timing_ms) }}</div><div class="stat-label">检索耗时</div></div>
          <div class="stat"><div class="stat-num">{{ result.method }}</div><div class="stat-label">排序方式</div></div>
          <div v-if="cache" class="stat"><span class="seal" :class="cache.cls">{{ cache.text }}</span><div class="stat-label">{{ cache.sub }}</div></div>
          <div class="stat"><div class="stat-num">{{ result.candidate_stats?.herbs ?? '—' }}</div><div class="stat-label">候选药材</div></div>
        </div>
        <p v-if="result.rerank_note" class="notice">{{ result.rerank_note }}</p>
        <div class="fret"></div>
        <div class="channels">
          <div class="channel">
            <h4>稠密<small>Dense · 文本块级</small></h4>
            <ol><li v-for="(c, i) in result.channels.dense" :key="'d' + i"><span class="num">{{ NUMS[i] }}</span><span class="nm">{{ cleanName(c.name) }}</span><em>{{ c.score.toFixed(3) }}</em></li></ol>
          </div>
          <div class="channel">
            <h4>稀疏<small>Sparse · 文本块级</small></h4>
            <ol><li v-for="(c, i) in result.channels.sparse" :key="'s' + i"><span class="num">{{ NUMS[i] }}</span><span class="nm">{{ cleanName(c.name) }}</span><em>{{ c.score.toFixed(3) }}</em></li></ol>
          </div>
          <div class="channel">
            <h4>融合<small>RRF 粗排 · 药材级</small></h4>
            <ol><li v-for="(c, i) in result.rrf_coarse_top" :key="'r' + i"><span class="num">{{ NUMS[i] }}</span><span class="nm">{{ cleanName(c.name) }}</span><em>{{ c.rrf_score.toFixed(4) }}</em></li></ol>
          </div>
        </div>
      </div>

      <p v-if="!result.results.length" class="notice">库中未寻得相契药材，可先往「采药」页入库。</p>

      <article v-for="(r, i) in result.results" :id="`herb-${i}`" :key="r.id || i" class="paper-card herb-card">
        <div class="herb-rank"><span>{{ NUMS[i] }}</span></div>
        <div class="herb-body">
          <header class="herb-head">
            <h3 class="herb-name">{{ cleanName(r.name) }}</h3>
            <span class="seal small">{{ r.score_method === 'rerank' ? '精排' : '粗排' }}</span>
            <span class="spacer"></span>
            <RouterLink v-if="r.id" class="link-out" :to="{ path: '/bencao', query: { id: r.id } }">图鉴详情</RouterLink>
          </header>
          <p v-if="r.alias" class="herb-alias">别名：{{ r.alias }}</p>
          <div class="score-line">
            <span class="score-bar"><i :style="{ width: (r.score / maxScore) * 100 + '%' }"></i></span>
            <span class="score-val">相契度 {{ r.score.toFixed(4) }}</span>
          </div>
          <p class="herb-text">{{ cleanSnippet(r.snippet) }}</p>
          <div class="herb-imgs">
            <figure v-for="(img, k) in r.images" :key="k" class="mat" @click="preview = img">
              <img :src="img.url" :alt="img.name || r.name" loading="lazy" referrerpolicy="no-referrer" />
              <figcaption>{{ cleanName(img.name || r.name) }}</figcaption>
            </figure>
            <div v-if="!r.images.length" class="mat empty">暂无图谱</div>
          </div>
        </div>
      </article>
    </template>

    <div v-if="preview" class="lightbox" @click="preview = null">
      <figure>
        <img :src="preview.url" referrerpolicy="no-referrer" />
        <figcaption>{{ cleanName(preview.name) }}</figcaption>
      </figure>
    </div>
  </section>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as api from '../api'
import SectionHead from '../components/SectionHead.vue'
import InkLoader from '../components/InkLoader.vue'

const LETTERS = [...'ABCDEFGHIJKLMNOPQRSTUVWXYZ', '#']
const route = useRoute()
const router = useRouter()

const data = ref(null)
const loading = ref(true)
const error = ref('')
const letter = ref('')
const keyword = ref('')
const detail = ref(null)
const detailLoading = ref(false)
const detailError = ref('')
const activeImg = ref(0)
const showText = ref(false)

const items = computed(() => {
  const kw = keyword.value.trim().toLowerCase().replace(/\s+/g, '')
  return (data.value?.items || []).filter((h) => {
    if (letter.value && h.initial !== letter.value) return false
    if (!kw) return true
    return [h.name, h.alias, h.function, h.pinyin.replace(/\s+/g, '')].some((v) => v && v.toLowerCase().includes(kw))
  })
})
const groups = computed(() => {
  const map = new Map()
  for (const h of items.value) {
    if (!map.has(h.initial)) map.set(h.initial, [])
    map.get(h.initial).push(h)
  }
  return LETTERS.filter((l) => map.has(l)).map((l) => ({ letter: l, list: map.get(l) }))
})
const count = (l) => data.value?.letters?.[l] || 0
const utc = (s) => (s ? new Date(s.endsWith('Z') ? s : `${s}Z`).toLocaleString('zh-CN', { hour12: false }) : '—')

async function load() {
  loading.value = true
  error.value = ''
  try {
    data.value = await api.herbs()
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

const open = (id) => router.replace({ query: { ...route.query, id } })
function close() {
  const { id, ...rest } = route.query
  router.replace({ query: rest })
}
const askAbout = (name) => router.push({ path: '/', query: { q: `${name}有什么功效与作用？` } })

// 详情跟随地址栏 ?id=，可直接分享某味药材的链接
watch(() => route.query.id, async (id) => {
  document.body.style.overflow = id ? 'hidden' : ''
  if (!id) { detail.value = null; return }
  detailLoading.value = true
  detailError.value = ''
  activeImg.value = 0
  showText.value = false
  try {
    detail.value = await api.herbDetail(id)
  } catch (e) {
    detail.value = null
    detailError.value = e.message
  } finally {
    detailLoading.value = false
  }
}, { immediate: true })

const onKey = (e) => { if (e.key === 'Escape' && route.query.id) close() }
onMounted(() => { load(); window.addEventListener('keydown', onKey) })
onBeforeUnmount(() => { window.removeEventListener('keydown', onKey); document.body.style.overflow = '' })
</script>

<template>
  <section>
    <SectionHead mark="图鉴" title="本草图鉴" :desc="`库中现藏 ${data?.total ?? '…'} 味药材，按拼音首字母编排；点开可看全部字段、图片与原文。`" />

    <div class="paper-card">
      <div class="row">
        <input v-model="keyword" class="brush-input" placeholder="检索药名、别名、拼音或功效，如：gancao、清热、止咳" />
        <span class="muted" style="font-size: 13px">共 {{ items.length }} 味</span>
      </div>
    </div>

    <nav class="letter-bar">
      <button class="letter-btn" :class="{ on: !letter }" @click="letter = ''">全</button>
      <button
        v-for="l in LETTERS" :key="l" class="letter-btn" :class="{ on: letter === l }" :disabled="!count(l)"
        :title="`${l} · ${count(l)} 味`" @click="letter = letter === l ? '' : l"
      >{{ l }}</button>
    </nav>

    <InkLoader v-if="loading" text="翻检图鉴中…" />
    <p v-if="error" class="notice error">{{ error }}</p>
    <p v-if="!loading && !error && !items.length" class="notice">没有找到相符的药材。</p>

    <div v-for="g in groups" :key="g.letter" class="letter-section">
      <h3 class="letter-head"><span>{{ g.letter }}</span><small>{{ g.list.length }} 味</small></h3>
      <div class="herb-grid">
        <button v-for="h in g.list" :key="h.id" class="herb-tile" @click="open(h.id)">
          <div class="tile-cover">
            <img v-if="h.cover" :src="h.cover" :alt="h.name" loading="lazy" referrerpolicy="no-referrer" />
            <span v-else class="tile-empty">{{ h.name.slice(0, 1) }}</span>
            <span v-if="h.image_count > 1" class="tile-count">{{ h.image_count }} 图</span>
          </div>
          <div class="tile-body">
            <div class="tile-name">{{ h.name }}</div>
            <div class="tile-pinyin">{{ h.pinyin }}</div>
            <span v-if="h.taste" class="tile-taste">{{ h.taste }}</span>
            <p class="tile-func">{{ h.function || h.alias || '—' }}</p>
          </div>
        </button>
      </div>
    </div>

    <Transition name="ink">
      <div v-if="route.query.id" class="modal-mask" @click.self="close">
        <article class="modal-scroll">
          <button class="modal-close" aria-label="关闭" @click="close">×</button>
          <InkLoader v-if="detailLoading" text="展卷中…" />
          <p v-else-if="detailError" class="notice error">{{ detailError }}</p>
          <div v-else-if="detail" class="detail">
            <div>
              <figure v-if="detail.images.length" class="mat gallery-main">
                <img :src="detail.images[activeImg].url" :alt="detail.name" referrerpolicy="no-referrer" />
              </figure>
              <div v-else class="mat empty gallery-main">暂无图谱</div>
              <div v-if="detail.images.length > 1" class="gallery-thumbs">
                <img
                  v-for="(im, i) in detail.images" :key="i" :src="im.url" :class="{ on: i === activeImg }"
                  referrerpolicy="no-referrer" @click="activeImg = i"
                />
              </div>
            </div>
            <div>
              <header class="detail-head">
                <span class="detail-initial">{{ detail.initial }}</span>
                <div>
                  <h2 class="herb-name">{{ detail.name }}</h2>
                  <div class="tile-pinyin">{{ detail.pinyin }}</div>
                </div>
              </header>
              <dl v-if="detail.fields.length" class="field-table">
                <template v-for="f in detail.fields" :key="f.key"><dt>{{ f.label }}</dt><dd>{{ f.value }}</dd></template>
              </dl>
              <p v-else class="muted">未识别到结构化字段，可展开原文查看。</p>
              <div class="row" style="margin-top: 16px">
                <button class="btn small" @click="askAbout(detail.name)">以此药问典</button>
                <button class="btn ghost small" @click="showText = !showText">{{ showText ? '收起原文' : '展开原文' }}</button>
                <a v-if="detail.source_url" class="link-out" :href="detail.source_url" target="_blank" rel="noopener">原始出处 ↗</a>
              </div>
              <p class="muted" style="margin: 10px 0 0; font-size: 12px">入库时间 {{ utc(detail.created_at) }}</p>
              <div v-if="showText" class="logs-scroll detail-text">{{ detail.text }}</div>
            </div>
          </div>
        </article>
      </div>
    </Transition>
  </section>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import * as api from '../api'
import SectionHead from '../components/SectionHead.vue'
import InkLoader from '../components/InkLoader.vue'

// 入库管道各节点，按后端日志 stage 对齐；像经络上的穴位依次点亮
const STAGES = [
  ['加载', '载'], ['判断/条件路由', '判'], ['解析', '析'], ['转Markdown', '文'], ['切分', '切'],
  ['向量化', '向'], ['写MySQL', '库'], ['写Milvus', '量'], ['提交', '提'], ['通知', '驿'], ['校验', '校'],
]
const LABELS = { '判断/条件路由': '条件路由', 转Markdown: '转 Markdown', 写MySQL: '写 MySQL', 写Milvus: '写 Milvus', 通知: '驿传通知' }
const FIELD_LABELS = {
  alias: '别名', source: '来源', origin: '产地', plant_name: '植物名', growth_environment: '生长环境',
  distribution: '分布', medicinal_part: '入药部分', collection_period: '采集期', collection_location: '采集地点',
  taste: '性味', function_text: '功能', indication: '主治',
}
const TYPES = [{ v: 'html', t: '网页' }, { v: 'pdf', t: 'PDF' }, { v: 'docx', t: 'Word' }]

const mode = ref('single')
const type = ref('html')
const refInput = ref('https://www.daquan.com/post/532.html')
const file = ref(null)
const fileInput = ref(null)
const dragOver = ref(false)
const crawlUrl = ref('')
const crawlLimit = ref(5)
const loading = ref(false)
const error = ref('')
const result = ref(null)
const health = ref(null)
const stats = ref(null)

const fmt = (d) => (typeof d === 'string' ? d : JSON.stringify(d))
const stages = computed(() => {
  const logs = result.value?.logs || []
  return STAGES.map(([key, ch], i) => {
    const log = logs.find((l) => l.stage === key)
    const detail = log ? fmt(log.detail) : ''
    return { key, ch, i, label: LABELS[key] || key, done: !!log, err: /错误|失败/.test(detail) }
  })
})
const fields = computed(() => Object.entries(result.value?.fields || {}).filter(([, v]) => v))
const canSubmit = computed(() => (type.value === 'html' ? !!refInput.value.trim() : !!file.value))

// 切换 PDF / Word 时，已选文件扩展名不符就清掉
watch(type, (t) => {
  if (file.value && !file.value.name.toLowerCase().endsWith(`.${t}`)) file.value = null
})

function setFile(f) {
  if (!f) return
  const ext = f.name.toLowerCase().split('.').pop()
  if (ext !== 'pdf' && ext !== 'docx') {
    error.value = ext === 'doc' ? '旧版 .doc 暂不支持，请先用 Word 另存为 .docx 再上传。' : '仅支持 PDF 与 Word(.docx) 文件。'
    return
  }
  error.value = ''
  type.value = ext
  file.value = f
}
const onPick = (e) => { setFile(e.target.files?.[0]); e.target.value = '' }
const onDrop = (e) => { dragOver.value = false; setFile(e.dataTransfer.files?.[0]) }

async function runIngest() {
  loading.value = true
  error.value = ''
  result.value = null
  try {
    if (mode.value === 'crawl') result.value = await api.crawl(crawlUrl.value || undefined, crawlLimit.value)
    else if (type.value === 'html') result.value = await api.ingest('html', refInput.value)
    else result.value = await api.uploadIngest(file.value)
    stats.value = await api.ingestStats().catch(() => null)
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

async function checkHealth() {
  try { health.value = await api.health() } catch (e) { error.value = e.message }
}
</script>

<template>
  <section>
    <SectionHead mark="采药" title="采而录之" desc="网页、PDF、Word 皆可入库。同名药材再次入库即为更新，替换旧记录；新增药材会邮件通知药库维护人。">
      <button class="btn ghost small" @click="checkHealth">诊 脉</button>
    </SectionHead>

    <div v-if="health" class="paper-card">
      <div class="row">
        <span class="kai">服务脉象：</span>
        <span v-for="(v, k) in health" :key="k" class="seal" :class="v === 'ok' ? 'jade' : ''">{{ k }} · {{ v === 'ok' ? '平和' : '有恙' }}</span>
      </div>
    </div>

    <div class="paper-card">
      <div class="row" style="margin-bottom: 16px">
        <div class="seg">
          <button :class="{ on: mode === 'single' }" @click="mode = 'single'">单篇采录</button>
          <button :class="{ on: mode === 'crawl' }" @click="mode = 'crawl'">批量采药</button>
        </div>
        <div v-if="mode === 'single'" class="seg">
          <button v-for="t in TYPES" :key="t.v" :class="{ on: type === t.v }" @click="type = t.v">{{ t.t }}</button>
        </div>
      </div>

      <template v-if="mode === 'single'">
        <div v-if="type === 'html'" class="row">
          <input v-model="refInput" class="brush-input" placeholder="药材页面网址，如 https://www.daquan.com/post/532.html" @keyup.enter="runIngest" />
          <button class="btn" :disabled="loading || !canSubmit" @click="runIngest">采 录</button>
        </div>
        <div v-else class="row" style="align-items: stretch">
          <div
            class="dropzone" :class="{ over: dragOver, 'has-file': file }"
            @click="fileInput.click()" @dragover.prevent="dragOver = true" @dragleave.prevent="dragOver = false" @drop.prevent="onDrop"
          >
            <input ref="fileInput" type="file" :accept="type === 'pdf' ? '.pdf' : '.docx'" hidden @change="onPick" />
            <div class="dropzone-seal">{{ type === 'pdf' ? 'PDF' : 'Word' }}</div>
            <p v-if="!file" class="kai" style="font-size: 17px">将{{ type === 'pdf' ? ' PDF ' : ' Word(.docx) ' }}文件拖到此处，或点击选择</p>
            <p v-else class="kai" style="font-size: 17px">{{ file.name }} <span class="muted" style="font-size: 13px">{{ Math.max(1, Math.round(file.size / 1024)) }} KB</span></p>
            <p class="muted" style="font-size: 12px">首行写药名，或写「药名：」；文中「性味：」「功能：」「主治：」等会自动识别，文内图片一并收录。</p>
          </div>
          <button class="btn" style="align-self: center" :disabled="loading || !canSubmit" @click="runIngest">采 录</button>
        </div>
      </template>
      <div v-else class="row">
        <input v-model="crawlUrl" class="brush-input" placeholder="可填单个详情页网址；留空则按数量批量采集" />
        <label class="field" style="width: 100px">数量<input v-model.number="crawlLimit" type="number" min="1" class="input" /></label>
        <button class="btn" :disabled="loading" @click="runIngest">开 采</button>
      </div>

      <div class="fret"></div>
      <div class="meridian" :class="{ flowing: loading }">
        <div v-for="s in stages" :key="s.key" class="acupoint" :class="{ done: s.done && !s.err, err: s.err }" :style="{ '--i': s.i }">
          <span class="acupoint-dot">{{ s.ch }}</span>
          <span class="acupoint-label">{{ s.label }}</span>
        </div>
      </div>
      <p v-if="error" class="notice error">{{ error }}</p>
    </div>

    <InkLoader v-if="loading" :text="mode === 'single' ? '采录中… 正沿入库经络逐穴运行' : '批量采药中…'" hint="首次入库需加载向量模型，请稍候。" />

    <template v-if="result && !loading">
      <div v-if="mode === 'single'" class="grid-2">
        <div class="paper-card">
          <h3 class="card-title">
            {{ result.name || '入库结果' }}
            <span class="seal" :class="result.status === 'COMMITTED' ? 'jade' : ''">{{ result.status === 'COMMITTED' ? '已入库' : result.status }}</span>
            <span v-if="result.action === 'created'" class="seal small indigo">新增 · 已投递通知</span>
            <span v-else-if="result.action === 'updated'" class="seal small ochre">更新 · 替换旧记录 {{ result.replaced.length }} 条</span>
          </h3>
          <p v-if="result.error" class="notice error">{{ result.error }}</p>
          <div class="stats">
            <div class="stat"><div class="stat-num">{{ result.chunk_count ?? '—' }}</div><div class="stat-label">文本块</div></div>
            <div class="stat"><div class="stat-num">{{ result.image_urls?.length ?? 0 }}</div><div class="stat-label">图片</div></div>
          </div>
          <dl v-if="fields.length" class="field-table">
            <template v-for="[k, v] in fields" :key="k"><dt>{{ FIELD_LABELS[k] || k }}</dt><dd>{{ v }}</dd></template>
          </dl>
          <div v-if="result.image_urls?.length" class="herb-imgs" style="margin-top: 14px">
            <figure v-for="(u, i) in result.image_urls" :key="i" class="mat"><img :src="u" referrerpolicy="no-referrer" /></figure>
          </div>
          <div v-if="result.status === 'COMMITTED' && result.herb_id" class="row" style="margin-top: 14px">
            <RouterLink class="link-out" :to="{ path: '/bencao', query: { id: result.herb_id } }">在图鉴中查看</RouterLink>
            <RouterLink v-if="result.action === 'created'" class="link-out" to="/courier">查看邮件投递</RouterLink>
          </div>
        </div>
        <div class="paper-card">
          <h3 class="card-title">运行日志</h3>
          <div class="logs-scroll">
            <div v-for="(l, i) in result.logs" :key="i"><b>{{ LABELS[l.stage] || l.stage }}</b>{{ fmt(l.detail) }}</div>
          </div>
        </div>
      </div>

      <div v-else class="paper-card">
        <h3 class="card-title">采药账目</h3>
        <div class="stats">
          <div class="stat"><div class="stat-num">{{ result.found }}</div><div class="stat-label">发现详情页</div></div>
          <div class="stat"><div class="stat-num jade">{{ result.ok }}</div><div class="stat-label">成功入库</div></div>
          <div class="stat"><div class="stat-num cinnabar">{{ result.failed.length }}</div><div class="stat-label">失败</div></div>
        </div>
        <details v-if="result.failed.length">
          <summary class="kai">失败明细</summary>
          <div class="logs-scroll"><div v-for="(f, i) in result.failed" :key="i"><b>{{ i + 1 }}</b>{{ f.url }} — {{ f.error }}</div></div>
        </details>
      </div>
    </template>

    <div v-if="stats?.stats?.length" class="paper-card">
      <h3 class="card-title">入库账册</h3>
      <div class="row">
        <span v-for="s in stats.stats" :key="s.mysql_status" class="seal" :class="s.mysql_status === 'COMMITTED' ? 'jade' : 'ochre'">{{ s.mysql_status }} · {{ s.count }}</span>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import * as api from '../api'
import SectionHead from '../components/SectionHead.vue'

const LEVEL = {
  fatal: { cn: '致命', cls: 'fatal', to: '主送接口人 + 抄送领导（升级处理）' },
  severe: { cn: '严重', cls: 'severe', to: '主送接口人' },
}
const SOURCE = { app: '应用异常（含堆栈）', prometheus: 'Prometheus 指标规则' }

const config = ref(null)
const alerts = ref([])
const stats = ref(null)
const health = ref(null)
const error = ref('')
const loading = ref(false)
const showResolved = ref(false)
const expanded = ref(null)
const demoBusy = ref('')
const updatedAt = ref(null)
let timer = null

const visible = computed(() =>
  showResolved.value ? alerts.value : alerts.value.filter((a) => a.status === 'ACTIVE'),
)
const grafanaEmbed = computed(() =>
  config.value ? `${config.value.grafana_url}/d/tcm-eagle/?kiosk&theme=light&refresh=15s` : '',
)

const utc = (s) => (s ? new Date(s.endsWith('Z') ? s : `${s}Z`) : null)
const fmt = (s) => { const d = utc(s); return d ? d.toLocaleString('zh-CN', { hour12: false }) : '—' }
const shortFile = (f) => (f ? f.split('/app/').pop() : '—')

async function refresh() {
  if (loading.value) return
  loading.value = true
  try {
    const [c, a, s, h] = await Promise.all([
      config.value ? Promise.resolve(config.value) : api.eagleConfig(),
      api.alerts(60),
      api.alertStats(),
      api.health().catch(() => null),
    ])
    config.value = c; alerts.value = a; stats.value = s; health.value = h
    updatedAt.value = new Date()
    error.value = ''
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

async function resolve(a) {
  try { await api.resolveAlert(a.id); await refresh() } catch (e) { error.value = e.message }
}

async function demo(level) {
  demoBusy.value = level
  try { await api.alertDemo(level); await refresh() } catch (e) { error.value = e.message } finally { demoBusy.value = '' }
}

onMounted(() => { refresh(); timer = setInterval(refresh, 10000) })
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <section>
    <SectionHead mark="鹰眼" title="鹰眼监控" desc="Prometheus 采集指标 · Grafana 看板呈现 · 异常按等级通知接口人，致命告警升级抄送领导。">
      <button class="btn ghost small" :disabled="loading" @click="refresh">刷 新</button>
    </SectionHead>

    <p v-if="error" class="notice error">{{ error }}</p>

    <!-- 总览 -->
    <div class="paper-card">
      <div class="stats">
        <div class="stat">
          <div class="stat-num" :class="stats?.fatal ? 'cinnabar' : 'jade'">{{ stats?.fatal ?? '—' }}</div>
          <div class="stat-label">致命告警</div>
        </div>
        <div class="stat">
          <div class="stat-num" :class="stats?.severe ? 'ochre' : 'jade'">{{ stats?.severe ?? '—' }}</div>
          <div class="stat-label">严重告警</div>
        </div>
        <div class="stat">
          <span class="seal" :class="health?.mysql === 'ok' ? 'jade' : ''">MySQL {{ health?.mysql === 'ok' ? '正常' : '异常' }}</span>
          <div class="stat-label">关系库</div>
        </div>
        <div class="stat">
          <span class="seal" :class="health?.milvus === 'ok' ? 'jade' : ''">Milvus {{ health?.milvus === 'ok' ? '正常' : '异常' }}</span>
          <div class="stat-label">向量库</div>
        </div>
        <div class="stat">
          <div class="stat-num" style="font-size: 15px">{{ updatedAt ? updatedAt.toLocaleTimeString('zh-CN', { hour12: false }) : '—' }}</div>
          <div class="stat-label">最近巡检（每 10 秒）</div>
        </div>
      </div>
    </div>

    <div class="grid-2">
      <!-- 责任人 -->
      <div class="paper-card">
        <h3 class="card-title">责任人与通知规则</h3>
        <dl class="field-table">
          <dt>监控项目</dt><dd>{{ config?.project || '—' }}</dd>
          <dt>接口人</dt><dd>{{ config?.owner?.name }}　<span class="muted">{{ config?.owner?.email || '未配置' }}</span></dd>
          <dt>其领导</dt><dd>{{ config?.manager?.name }}　<span class="muted">{{ config?.manager?.email || '未配置' }}</span></dd>
        </dl>
        <div class="fret"></div>
        <table class="ledger">
          <tr><th>等级</th><th>收件人</th></tr>
          <tr><td><span class="seal small ochre">严重</span></td><td>主送接口人</td></tr>
          <tr><td><span class="seal small">致命</span></td><td>主送接口人 + <b>抄送领导（升级处理）</b></td></tr>
        </table>
      </div>

      <!-- 监控入口 + 演练 -->
      <div class="paper-card">
        <h3 class="card-title">监控组件</h3>
        <div class="row">
          <a class="link-out" :href="config?.grafana_url" target="_blank" rel="noopener">Grafana 看板 ↗</a>
          <a class="link-out" :href="config?.prometheus_url" target="_blank" rel="noopener">Prometheus ↗</a>
          <a class="link-out" :href="`${config?.prometheus_url}/alerts`" target="_blank" rel="noopener">告警规则 ↗</a>
          <a class="link-out" :href="config?.alertmanager_url" target="_blank" rel="noopener">Alertmanager ↗</a>
        </div>
        <div class="fret"></div>
        <h3 class="card-title">告警链路演练</h3>
        <p class="muted" style="font-size: 13px; margin-top: -4px">
          主动制造一次真实异常，走完整链路：捕获堆栈 → 定位文件/方法/行号 → 落库 → 按等级发邮件。
        </p>
        <div class="row">
          <button class="btn small" :disabled="demoBusy === 'severe'" @click="demo('severe')">
            {{ demoBusy === 'severe' ? '触发中…' : '触发严重告警' }}
          </button>
          <button class="btn small" style="background: var(--cinnabar-deep)" :disabled="demoBusy === 'fatal'" @click="demo('fatal')">
            {{ demoBusy === 'fatal' ? '触发中…' : '触发致命告警（升级）' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 告警明细 -->
    <div class="paper-card">
      <h3 class="card-title">
        异常明细
        <span class="seal small">{{ visible.length }} 条</span>
        <span class="spacer"></span>
        <label class="toggle"><input v-model="showResolved" type="checkbox" /><span class="toggle-box"></span>含已处理</label>
      </h3>
      <p v-if="!visible.length" class="notice jade">当前没有未处理告警，RAG 项目运行正常。</p>

      <article v-for="a in visible" :key="a.id" class="alert-row" :class="[LEVEL[a.level]?.cls, { done: a.status === 'RESOLVED' }]">
        <div class="alert-head">
          <span class="level-tag" :class="LEVEL[a.level]?.cls">{{ LEVEL[a.level]?.cn || a.level }}</span>
          <b class="alert-title">{{ a.title }}</b>
          <span class="seal small ink">{{ SOURCE[a.source] || a.source }}</span>
          <span v-if="a.occurrences > 1" class="seal small ochre">累计 {{ a.occurrences }} 次</span>
          <span v-if="a.status === 'RESOLVED'" class="seal small jade">已处理</span>
          <span class="spacer"></span>
          <span class="muted" style="font-size: 12px">{{ fmt(a.created_at) }}</span>
        </div>
        <div class="alert-msg">{{ a.exception_type }}: {{ a.message }}</div>
        <div class="alert-root">
          <span>文件 <code>{{ shortFile(a.file) }}</code></span>
          <span>方法 <code>{{ a.method || '—' }}()</code></span>
          <span>行号 <code>{{ a.line || '—' }}</code></span>
          <span v-if="a.request_path">接口 <code>{{ a.request_path }}</code></span>
        </div>
        <p v-if="a.root_hint" class="muted" style="font-size: 12px; margin: 6px 0 0">根源：{{ a.root_hint }}</p>
        <div class="row" style="margin-top: 8px">
          <button v-if="a.stack" class="btn ghost small" @click="expanded = expanded === a.id ? null : a.id">
            {{ expanded === a.id ? '收起堆栈' : '查看堆栈' }}
          </button>
          <button v-if="a.status === 'ACTIVE'" class="btn ghost small" @click="resolve(a)">标记已处理</button>
        </div>
        <pre v-if="expanded === a.id" class="alert-stack">{{ a.stack }}</pre>
      </article>
    </div>

    <!-- Grafana 看板内嵌 -->
    <div class="paper-card">
      <h3 class="card-title">
        Grafana 监控看板
        <span class="spacer"></span>
        <a class="link-out" :href="grafanaEmbed" target="_blank" rel="noopener">新窗口打开 ↗</a>
      </h3>
      <iframe v-if="grafanaEmbed" :src="grafanaEmbed" class="grafana-frame" title="鹰眼 Grafana 看板"></iframe>
      <p class="muted" style="font-size: 12px">
        若此处空白，请确认 Grafana 已启动（docker compose up -d grafana），或点右上角在新窗口打开。
      </p>
    </div>
  </section>
</template>

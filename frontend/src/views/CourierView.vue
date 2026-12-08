<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import * as api from '../api'
import SectionHead from '../components/SectionHead.vue'

const STATUS = {
  QUEUED: { t: '候传', cls: 'ochre' },
  SENT: { t: '已达', cls: 'jade' },
  FAILED: { t: '失传', cls: '' },
}
const kafkaUiUrl = `${location.protocol}//${location.hostname}:8080`

const stats = ref(null)
const list = ref([])
const error = ref('')
const refreshing = ref(false)
const auto = ref(true)
const updatedAt = ref(null)
const resending = ref(null)
let timer = null

const connected = computed(() => !!stats.value?.connected)
const lag = computed(() => stats.value?.total_lag ?? 0)
const counts = computed(() => list.value.reduce((acc, r) => ({ ...acc, [r.status]: (acc[r.status] || 0) + 1 }), {}))

async function refresh() {
  if (refreshing.value) return
  refreshing.value = true
  try {
    const [s, n] = await Promise.all([api.kafkaStats(8), api.notifications(50)])
    stats.value = s
    list.value = n
    error.value = s.error ? `驿站连接异常：${s.error}` : ''
    updatedAt.value = new Date()
  } catch (e) {
    error.value = e.message
  } finally {
    refreshing.value = false
  }
}

async function resend(row) {
  resending.value = row.id
  try {
    await api.resendNotification(row.id)
    await refresh()
  } catch (e) {
    error.value = e.message
  } finally {
    resending.value = null
  }
}

function schedule(on) {
  clearInterval(timer)
  timer = on ? setInterval(refresh, 5000) : null
}
watch(auto, schedule)
onMounted(() => { refresh(); schedule(auto.value) })
onBeforeUnmount(() => clearInterval(timer))

// MySQL 里存的是 UTC 且不带时区
const utc = (s) => (s ? new Date(s.endsWith('Z') ? s : `${s}Z`) : null)
const fmtTime = (d) => (d ? d.toLocaleString('zh-CN', { hour12: false }) : '—')
const pct = (p, v) => (p.end > p.begin ? ((v - p.begin) / (p.end - p.begin)) * 100 : 0)
</script>

<template>
  <section>
    <SectionHead mark="驿传" title="驿站传书" desc="入库成功后，书信先投入 Kafka 驿站，由驿卒（email_worker 消费者）依次取件、快马（SMTP）送达，入库主流程不必等候。">
      <label class="toggle"><input v-model="auto" type="checkbox" /><span class="toggle-box"></span>每 5 秒巡查</label>
      <button class="btn ghost small" :disabled="refreshing" @click="refresh">巡 查</button>
      <a class="link-out" :href="kafkaUiUrl" target="_blank" rel="noopener">Kafka 管理台 ↗</a>
    </SectionHead>

    <p v-if="error" class="notice error">{{ error }}</p>

    <div class="paper-card">
      <h3 class="card-title">
        传书路线
        <span class="seal" :class="connected ? 'jade' : ''">{{ connected ? '驿路通畅' : '驿路阻断' }}</span>
        <span class="spacer"></span>
        <span class="muted" style="font-family: var(--serif); font-size: 12px; font-weight: 400">
          上次巡查 {{ updatedAt ? updatedAt.toLocaleTimeString('zh-CN', { hour12: false }) : '—' }}
        </span>
      </h3>
      <div class="relay">
        <div class="track"></div>
        <div v-if="connected" class="courier-dot" :class="{ fast: lag > 0 }">信</div>
        <div class="station live"><div class="station-icon">采</div><div class="station-name">采药入库</div><div class="station-sub">Producer<br />入库成功后投递</div></div>
        <div class="station" :class="connected ? 'live' : 'dead'"><div class="station-icon">驿</div><div class="station-name">驿站</div><div class="station-sub">Kafka Topic<br />{{ stats?.topic || '—' }}</div></div>
        <div class="station" :class="connected ? 'live' : 'dead'"><div class="station-icon">卒</div><div class="station-name">驿卒</div><div class="station-sub">Consumer Group<br />{{ stats?.group || '—' }}</div></div>
        <div class="station live"><div class="station-icon">马</div><div class="station-name">快马</div><div class="station-sub">SMTP<br />未配置时演练发送</div></div>
        <div class="station live"><div class="station-icon">函</div><div class="station-name">收信人</div><div class="station-sub">主送 · 抄送 · 密送</div></div>
      </div>
    </div>

    <div class="paper-card">
      <div class="stats">
        <div class="stat"><div class="stat-num">{{ stats?.brokers?.length ?? '—' }}</div><div class="stat-label">驿站节点</div></div>
        <div class="stat"><div class="stat-num">{{ stats?.total_messages ?? 0 }}</div><div class="stat-label">累计投递</div></div>
        <div class="stat"><div class="stat-num" :class="lag ? 'cinnabar' : 'jade'">{{ lag }}</div><div class="stat-label">待取书信 Lag</div></div>
        <div class="stat"><div class="stat-num jade">{{ counts.SENT || 0 }}</div><div class="stat-label">已送达</div></div>
        <div class="stat"><div class="stat-num cinnabar">{{ counts.FAILED || 0 }}</div><div class="stat-label">失传</div></div>
      </div>
    </div>

    <div class="grid-2">
      <div class="paper-card">
        <h3 class="card-title">分区位点</h3>
        <p v-if="!stats?.partitions?.length" class="muted">尚无分区数据——入库一味药材即会自动建出 Topic。</p>
        <div v-for="p in stats?.partitions || []" :key="p.partition" class="partition">
          <span class="kai">分区 {{ p.partition }}</span>
          <span class="p-track">
            <i class="p-read" :style="{ width: pct(p, p.committed) + '%' }"></i>
            <i class="p-lag" :style="{ left: pct(p, p.committed) + '%', width: 100 - pct(p, p.committed) + '%' }"></i>
          </span>
          <span class="muted">已取 {{ p.committed }} / 共 {{ p.end }} · 待取 {{ p.lag }}</span>
        </div>
        <div class="legend" style="margin-top: 10px">
          <span><i style="background: var(--jade); border-color: var(--jade)"></i>已被驿卒取走</span>
          <span><i style="background: var(--cinnabar); border-color: var(--cinnabar)"></i>积压待取</span>
        </div>
        <div v-if="stats?.brokers?.length" class="row" style="margin-top: 12px">
          <span v-for="b in stats.brokers" :key="b.node_id" class="seal small indigo">节点 {{ b.node_id }} · {{ b.host }}:{{ b.port }}</span>
        </div>
      </div>

      <div class="paper-card">
        <h3 class="card-title">最近书信</h3>
        <p v-if="!stats?.messages?.length" class="muted">驿站暂无书信。</p>
        <ul class="timeline">
          <li v-for="m in stats?.messages || []" :key="`${m.partition}-${m.offset}`" class="letter">
            <div class="letter-head">
              <b>{{ m.value?.herb_name || '（未知药材）' }}</b>
              <span class="seal small">{{ m.value?.template === 'v2' ? '美化笺' : '素笺' }}</span>
              <span class="letter-meta">位点 #{{ m.offset }} · {{ fmtTime(new Date(m.timestamp)) }}</span>
            </div>
            <div class="letter-meta">
              主送 {{ m.value?.to_addr || '—' }}<template v-if="m.value?.cc_addr"> · 抄送 {{ m.value.cc_addr }}</template>
            </div>
          </li>
        </ul>
      </div>
    </div>

    <div class="paper-card">
      <h3 class="card-title">书信账册</h3>
      <div class="table-wrap">
        <table class="ledger">
          <tr><th>编号</th><th>药材</th><th>主题</th><th>收件</th><th>笺式</th><th>状态</th><th>投递</th><th>送达</th><th></th></tr>
          <tr v-if="!list.length"><td colspan="9" class="muted">暂无记录。去「采药」页入库一味药材即可触发。</td></tr>
          <tr v-for="r in list" :key="r.id">
            <td>{{ r.id }}</td>
            <td class="kai" style="font-size: 16px; white-space: nowrap">{{ r.herb_name }}</td>
            <td>{{ r.subject }}</td>
            <td style="font-size: 12px; line-height: 1.6">
              主 {{ r.to_addr }}
              <div v-if="r.cc_addr">抄 {{ r.cc_addr }}</div>
              <div v-if="r.bcc_addr">密 {{ r.bcc_addr }}</div>
            </td>
            <td style="white-space: nowrap">{{ r.template === 'v2' ? '美化' : '原样' }}</td>
            <td>
              <span class="seal small" :class="STATUS[r.status]?.cls">{{ STATUS[r.status]?.t || r.status }}</span>
              <div v-if="r.error_message" class="muted" style="font-size: 11px">{{ r.error_message }}</div>
            </td>
            <td style="font-size: 12px">{{ fmtTime(utc(r.created_at)) }}</td>
            <td style="font-size: 12px">{{ fmtTime(utc(r.sent_at)) }}</td>
            <td><button class="btn ghost small" :disabled="resending === r.id" @click="resend(r)">重传</button></td>
          </tr>
        </table>
      </div>
      <p class="notice" style="margin-bottom: 0">
        未配置 TCM_SMTP_* 时，驿卒会「演练发送」：完整走完 Kafka 投递与消费、状态记为已达，但不会真正发出邮件。
      </p>
    </div>
  </section>
</template>

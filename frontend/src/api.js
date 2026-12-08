async function request(method, url, body, signal) {
  const opts = { method, headers: { 'Content-Type': 'application/json' }, signal }
  if (body !== undefined) opts.body = JSON.stringify(body)
  const resp = await fetch(url, opts)
  const data = await resp.json().catch(() => ({}))
  if (!resp.ok) {
    throw new Error(data.detail || `${resp.status} ${resp.statusText}`)
  }
  return data
}

export const search = (query, enable_rerank, top_k, signal) =>
  request('POST', '/api/search', { query, enable_rerank, top_k }, signal)

// 流式读取 DeepSeek 润色答案，每收到一段就回调 onDelta
export async function streamAnswer(query, herbIds, onDelta, { signal, fresh = false } = {}) {
  const resp = await fetch('/api/answer/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, herb_ids: herbIds, fresh }),
    signal,
  })
  if (!resp.ok) {
    const data = await resp.json().catch(() => ({}))
    throw new Error(data.detail || `${resp.status} ${resp.statusText}`)
  }
  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    onDelta(decoder.decode(value, { stream: true }))
  }
  return { cache: resp.headers.get('X-Cache-Hit') }
}

export const ingest = (source_type, source_ref) =>
  request('POST', '/api/ingestions', { source_type, source_ref })

export async function uploadIngest(file) {
  const form = new FormData()
  form.append('file', file)
  const resp = await fetch('/api/ingestions/upload', { method: 'POST', body: form })
  const data = await resp.json().catch(() => ({}))
  if (!resp.ok) throw new Error(data.detail || `${resp.status} ${resp.statusText}`)
  return data
}

export const crawl = (url, limit) =>
  request('POST', '/api/ingestions/crawl', { url, limit })

export const ingestStats = () => request('GET', '/api/ingestions/stats')

export const runEvaluation = (dataset, top_k) =>
  request('POST', '/api/evaluations/run', { dataset, top_k })

export const graphBuild = () => request('POST', '/api/graph/build')

export const graphQuery = (herb_a, herb_b) =>
  request('POST', '/api/graph/query', { herb_a, herb_b })

export const health = () => request('GET', '/api/health')

export const notifications = (limit = 50) => request('GET', `/api/notifications?limit=${limit}`)

export const resendNotification = (id) => request('POST', `/api/notifications/${id}/resend`)

export const kafkaStats = (peek = 10) => request('GET', `/api/kafka/stats?peek=${peek}`)

export const cacheStats = () => request('GET', '/api/cache/stats')

export const herbs = () => request('GET', '/api/herbs')

export const herbDetail = (id) => request('GET', `/api/herbs/${id}`)

// ---- 鹰眼监控 ----
export const eagleConfig = () => request('GET', '/api/eagle/config')

export const alerts = (limit = 50, status) =>
  request('GET', `/api/alerts?limit=${limit}${status ? `&status=${status}` : ''}`)

export const alertStats = () => request('GET', '/api/alerts/stats')

export const resolveAlert = (id) => request('POST', `/api/alerts/${id}/resolve`)

export const alertDemo = (level) => request('POST', `/api/alerts/demo?level=${level}`)

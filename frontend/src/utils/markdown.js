// 极简且安全的 Markdown 渲染：先整体转义 HTML，再处理小标题 / 列表 / 加粗 / 出处编号
const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }
const escape = (s) => s.replace(/[&<>"']/g, (c) => ESC[c])
const inline = (t) => t
  .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
  .replace(/〔([壹贰叁肆伍陆柒捌玖拾])〕/g, '<sup class="cite" title="跳到该药笺">$1</sup>')

export function renderMarkdown(src = '') {
  let html = ''
  let inList = false
  for (const raw of escape(src).split('\n')) {
    const line = raw.trim()
    const li = line.match(/^[-*]\s+(.*)$/)
    if (li) {
      if (!inList) { html += '<ul>'; inList = true }
      html += `<li>${inline(li[1])}</li>`
      continue
    }
    if (inList) { html += '</ul>'; inList = false }
    const h = line.match(/^#{1,6}\s+(.*)$/)
    if (h) html += `<h4>${inline(h[1])}</h4>`
    else if (line) html += `<p>${inline(line)}</p>`
  }
  if (inList) html += '</ul>'
  return html
}

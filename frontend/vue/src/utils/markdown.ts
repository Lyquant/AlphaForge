/**
 * A deliberately small, safe Markdown renderer for assistant messages.
 *
 * The transcript is untrusted model output, so raw HTML is escaped before any
 * markup is added. Only the shapes a research answer actually uses are
 * supported: headings, lists, quotes, fenced code, inline code, bold/italic and
 * http(s) links. Anything else stays text.
 */

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function safeUrl(value: string): string {
  const url = value.trim()
  if (/^https?:\/\//i.test(url)) return escapeHtml(url)
  return '#'
}

function inline(value: string): string {
  let text = escapeHtml(value)
  text = text.replace(/`([^`]+)`/g, (_match, code: string) => `<code>${code}</code>`)
  text = text.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
  text = text.replace(/__([^_]+)__/g, '<strong>$1</strong>')
  text = text.replace(/(^|[\s(])\*([^*\n]+)\*/g, '$1<em>$2</em>')
  text = text.replace(
    /\[([^\]]+)\]\(([^)\s]+)\)/g,
    (_match, label: string, url: string) =>
      `<a href="${safeUrl(url)}" target="_blank" rel="noopener noreferrer">${label}</a>`,
  )
  return text
}

export function renderMarkdown(source: string): string {
  const input = String(source || '').replace(/\r\n?/g, '\n')
  if (!input.trim()) return ''

  const blocks: string[] = []
  const withPlaceholders = input.replace(
    /```([^\n`]*)\n([\s\S]*?)(?:```|$)/g,
    (_match, language: string, code: string) => {
      const lang = String(language || '')
        .trim()
        .replace(/[^a-zA-Z0-9_+-]/g, '')
      blocks.push(
        `<pre class="md-code"><code${lang ? ` class="language-${lang}"` : ''}>${escapeHtml(
          code.replace(/\n$/, ''),
        )}</code></pre>`,
      )
      return `\u0000BLOCK${blocks.length - 1}\u0000`
    },
  )

  const lines = withPlaceholders.split('\n')
  const out: string[] = []
  let list: 'ul' | 'ol' | '' = ''
  let paragraph: string[] = []

  const flushParagraph = () => {
    if (!paragraph.length) return
    out.push(`<p>${inline(paragraph.join(' '))}</p>`)
    paragraph = []
  }
  const closeList = () => {
    if (!list) return
    out.push(`</${list}>`)
    list = ''
  }

  for (const raw of lines) {
    const line = raw.trimEnd()
    const block = line.match(/^\u0000BLOCK(\d+)\u0000$/)
    if (block) {
      flushParagraph()
      closeList()
      out.push(blocks[Number(block[1])] || '')
      continue
    }
    if (!line.trim()) {
      flushParagraph()
      closeList()
      continue
    }
    const heading = line.match(/^(#{1,4})\s+(.*)$/)
    if (heading) {
      flushParagraph()
      closeList()
      const level = heading[1].length + 2
      out.push(`<h${level}>${inline(heading[2])}</h${level}>`)
      continue
    }
    if (/^\s*([-*_])\1{2,}\s*$/.test(line)) {
      flushParagraph()
      closeList()
      out.push('<hr />')
      continue
    }
    const quote = line.match(/^>\s?(.*)$/)
    if (quote) {
      flushParagraph()
      closeList()
      out.push(`<blockquote>${inline(quote[1])}</blockquote>`)
      continue
    }
    const unordered = line.match(/^\s*[-*+]\s+(.*)$/)
    const ordered = line.match(/^\s*\d+[.)]\s+(.*)$/)
    if (unordered || ordered) {
      flushParagraph()
      const kind = unordered ? 'ul' : 'ol'
      if (list !== kind) {
        closeList()
        out.push(`<${kind}>`)
        list = kind
      }
      out.push(`<li>${inline((unordered || ordered)![1])}</li>`)
      continue
    }
    paragraph.push(line.trim())
  }
  flushParagraph()
  closeList()
  return out.join('\n')
}

export function plainText(source: string, limit = 400): string {
  const text = String(source || '')
    .replace(/```[\s\S]*?```/g, ' [code] ')
    .replace(/[#>*_`]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
  return text.length > limit ? `${text.slice(0, limit)}…` : text
}

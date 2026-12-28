import MarkdownIt from 'markdown-it'
import cjk from 'markdown-it-cjk-friendly'
import footnotes from 'markdown-it-footnote'
import tasks from 'markdown-it-task-lists'
import { katex } from '@mdit/plugin-katex'

// Only trusted renderer rules may generate markup. Never fetch media from model replies.
const parser = new MarkdownIt({ html: false, linkify: true, breaks: true })
  .use(cjk)
  .use(footnotes)
  .use(tasks)
  .use(katex, {
    delimiters: 'all',
    mathFence: true,
    allowInlineWithSpace: true,
    trust: false,
    throwOnError: false,
    maxSize: 12,
    maxExpand: 500,
    logger: () => 'ignore' as const,
  })
// Accept common model fence aliases while keeping ordinary source blocks literal.
parser.core.ruler.after('block', 'math_fences', (state) => {
  for (const token of state.tokens) {
    if (token.type === 'fence' && /^(tex|latex)$/i.test(token.info.trim())) token.info = 'math'
  }
})
parser.validateLink = (url) => /^https?:\/\/[^\s]+$/i.test(url)
parser.renderer.rules.link_open = (tokens, idx, opts, _env, self) => {
  tokens[idx].attrSet('target', '_blank')
  tokens[idx].attrSet('rel', 'noopener noreferrer nofollow')
  return self.renderToken(tokens, idx, opts)
}
parser.renderer.rules.image = (tokens, idx) => parser.utils.escapeHtml(tokens[idx].content)
export function renderMarkdown(text: string, id = 'message') {
  try {
    // Some providers wrap an entire answer in a Markdown code fence.
    const wrapped = text.trim().match(/^\x60{3}(?:markdown|md)\s*\n([\s\S]+)\n\x60{3}$/i)
    return parser.render(wrapped?.[1] ?? text, { docId: id })
  } catch {
    return parser.utils.escapeHtml(text)
  }
}

import MarkdownIt from 'markdown-it'

// Keep model text inert. Never load remote media or render raw HTML.
const parser = new MarkdownIt({ html: false, linkify: false, breaks: true }).disable([
  'image',
  'link',
  'autolink',
])
export function renderMarkdown(text: string) {
  return parser.render(text)
}

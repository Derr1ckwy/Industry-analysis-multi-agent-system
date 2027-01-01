import DOMPurify from 'dompurify'
import { marked } from 'marked'

export function renderMarkdown(content: string): string {
  return DOMPurify.sanitize(marked.parse(content, { async: false, breaks: true }) as string, {
    USE_PROFILES: { html: true },
    FORBID_TAGS: ['img', 'video', 'audio', 'iframe', 'form', 'input', 'style', 'svg', 'math'],
    FORBID_ATTR: ['style', 'id', 'name'],
  })
}

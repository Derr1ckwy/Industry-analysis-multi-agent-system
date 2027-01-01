import { describe, expect, it } from 'vitest'
import { renderMarkdown } from '../src/lib/markdown'
import { canEditSources } from '../src/lib/presentation'

describe('untrusted report rendering', () => {
  it('preserves headings and research tables', () => {
    const html = renderMarkdown('# 研究报告\n\n| 指标 | 数值 |\n|---|---|\n| 样本 | 12 |')
    expect(html).toContain('<h1>研究报告</h1>')
    expect(html).toContain('<table>')
  })
  it('removes scripts, event handlers and javascript URLs', () => {
    const html = renderMarkdown(
      '<script>alert(1)</script><a href="javascript:alert(1)" onclick="alert(1)">点击</a>',
    )
    expect(html).not.toMatch(/<script|onclick|javascript:/i)
    expect(html).toContain('点击')
  })
  it('blocks remote tracking images and embedded forms', () => {
    const html = renderMarkdown(
      '![tracking](https://example.invalid/pixel)\n<form><input name="secret"></form><iframe src="https://example.invalid"></iframe>',
    )
    expect(html).not.toMatch(/<img|<form|<input|<iframe/i)
  })
  it('blocks CSS injection and named elements that could clobber application DOM', () => {
    expect(
      renderMarkdown(
        '<div id="app" name="location" style="position:fixed">正文</div><style>body{display:none}</style>',
      ),
    ).not.toMatch(/id=|name=|style=|<style/i)
  })
  it('locks source changes during execution and review to match backend policy', () => {
    expect(canEditSources('created')).toBe(true)
    expect(canEditSources('failed')).toBe(true)
    expect(canEditSources('waiting_human')).toBe(false)
    expect(canEditSources('writing')).toBe(false)
  })
})

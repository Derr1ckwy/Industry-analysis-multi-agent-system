import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError, request } from '../src/api'

afterEach(() => vi.unstubAllGlobals())
describe('API contract and errors', () => {
  it('encodes the version pair and maps comparison size errors to a recovery path', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ error: { code: 'report_comparison_too_large' } }), {
        status: 413,
      }),
    )
    vi.stubGlobal('fetch', fetcher)
    await expect(api.reportDiff('task/id', 'report/id', 'base&id', 3)).rejects.toMatchObject({
      status: 413,
      message: '报告超出在线对比范围，请分别下载两个版本核对原文。',
    })
    expect(fetcher.mock.calls[0][0]).toBe(
      '/api/tasks/task%2Fid/reports/report%2Fid/diff?base_report_id=base%26id&context=3',
    )
  })
  it('accepts queued 202 responses without treating the task as completed', async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValue(new Response(JSON.stringify({ status: 'queued' }), { status: 202 }))
    vi.stubGlobal('fetch', fetcher)
    expect(await api.start('task/id')).toEqual({ status: 'queued' })
    expect(fetcher.mock.calls[0][0]).toBe('/api/tasks/task%2Fid/start')
  })
  it('keeps multipart boundaries under browser control', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response('{}', { status: 201 }))
    vi.stubGlobal('fetch', fetcher)
    await api.upload('task', new File(['evidence'], 'sample.txt', { type: 'text/plain' }))
    const init = fetcher.mock.calls[0][1] as RequestInit
    expect(init.body).toBeInstanceOf(FormData)
    expect(new Headers(init.headers).has('Content-Type')).toBe(false)
  })
  it('reports queue saturation with a recoverable message and request ID', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          new Response(
            JSON.stringify({ error: { code: 'workflow_capacity_reached', request_id: 'req-1' } }),
            { status: 503 },
          ),
        ),
    )
    await expect(api.retry('task')).rejects.toMatchObject({
      status: 503,
      requestId: 'req-1',
      message: '当前执行队列已满，请稍后重试。',
    })
  })
  it('preserves aborts so route changes do not show false service errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new DOMException('cancelled', 'AbortError')))
    await expect(request('/tasks')).rejects.toMatchObject({ name: 'AbortError' })
  })
  it('turns network failures into an actionable error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    await expect(request('/tasks')).rejects.toBeInstanceOf(ApiError)
  })
  it('handles an HTML proxy error without exposing its raw body', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response('<h1>upstream failed</h1>', { status: 502 })),
    )
    await expect(request('/tasks')).rejects.toMatchObject({
      status: 502,
      message: '研究服务暂时不可用，请稍后重试。',
    })
  })
  it('uses the source reindex endpoint and returns its operational message', async () => {
    const result = {
      backend: 'chroma',
      indexed_chunks: 3,
      message: '已为当前任务重建 3 个证据分块的语义索引。',
    }
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify(result), { status: 200 }))
    vi.stubGlobal('fetch', fetcher)

    await expect(api.reindexSources('task/id')).resolves.toEqual(result)
    expect(fetcher.mock.calls[0][0]).toBe('/api/tasks/task%2Fid/sources/reindex')
    expect(fetcher.mock.calls[0][1]).toMatchObject({ method: 'POST' })
  })
})

import { describe, expect, it, vi } from 'vitest'
import { calls, mockFetch } from '../test/utils'
import { API_URL, ApiError, api } from './client'

describe('api client', () => {
  it('sends only the filters that are set', async () => {
    const fetchMock = mockFetch({ 'GET /entities': { body: [] } })
    await api.listEntities({ q: 'decants', shipping_scope: 'domestic', category: '', format: undefined })
    const [call] = calls(fetchMock)
    expect(call.url.origin + '/').toBe(new URL(API_URL).origin + '/')
    expect([...call.url.searchParams]).toEqual([
      ['q', 'decants'],
      ['shipping_scope', 'domestic'],
    ])
  })

  it('posts JSON with a content type and omits an empty flag note', async () => {
    const fetchMock = mockFetch({ 'POST /entities/a%20b/flags': { status: 201, body: { flag: {}, job: {} } } })
    await api.createFlag('a b', 'dead_url')
    const [call] = calls(fetchMock)
    expect(call.method).toBe('POST')
    expect(call.body).toEqual({ type: 'dead_url' })
    expect(fetchMock.mock.calls[0][1]?.headers).toEqual({ 'Content-Type': 'application/json' })
  })

  it('turns a string detail into the error message (404)', async () => {
    mockFetch({ 'GET /entities/missing': { status: 404, body: { detail: "entity 'missing' not found" } } })
    const error = await api.getEntity('missing').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 404, message: "entity 'missing' not found", issues: [] })
  })

  it('keeps 409 conflict messages from draft approval', async () => {
    mockFetch({ 'POST /drafts/3/approve': { status: 409, body: { detail: 'draft 3 is already approved' } } })
    await expect(api.approveDraft(3)).rejects.toMatchObject({ status: 409, message: 'draft 3 is already approved' })
  })

  it('reads the API path/message issues on 422', async () => {
    mockFetch({
      'POST /quick-add': {
        status: 422,
        body: { detail: [{ path: '$.items[1]', message: "'a b' is not a handle, social URL or website" }] },
      },
    })
    await expect(api.quickAdd(['ok', 'a b'])).rejects.toMatchObject({
      status: 422,
      issues: [{ path: '$.items[1]', message: "'a b' is not a handle, social URL or website" }],
    })
  })

  it("converts FastAPI's own loc/msg validation errors into paths", async () => {
    mockFetch({
      'POST /quick-add': {
        status: 422,
        body: { detail: [{ loc: ['body', 'items'], msg: 'List should have at least 1 item', type: 'too_short' }] },
      },
    })
    await expect(api.quickAdd([])).rejects.toMatchObject({
      issues: [{ path: '$.items', message: 'List should have at least 1 item' }],
    })
  })

  it('falls back to the status when the error body is not JSON', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('Bad gateway', { status: 502 })))
    await expect(api.listFlags()).rejects.toMatchObject({ status: 502, message: 'Request failed with status 502' })
  })

  it('propagates network failures', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new TypeError('Failed to fetch'))))
    await expect(api.listJobs()).rejects.toThrow('Failed to fetch')
  })
})

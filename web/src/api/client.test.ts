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

  it('calls Stage 4 endpoints and handles 204 on POST /recent', async () => {
    const fetchMock = mockFetch({
      'POST /search/nl': {
        body: {
          results: [],
          applied_filters: {
            q: 'perfume',
            entity_type: null,
            category: 'perfume',
            shipping_scope: null,
            origin_country: null,
            price_tier: null,
            format: null,
          },
          parser: 'rules',
          note: 'No LLM configured',
        },
      },
      'GET /recent': { body: [] },
      'POST /recent': { status: 204 },
      'GET /duty/meta': {
        body: {
          effective_date: '2026-12-01',
          disclaimer: 'Rough estimate.',
          countries: [],
          currencies: ['EUR'],
          chapters: [],
          category_chapters: {},
        },
      },
      'POST /duty/estimate': {
        body: {
          kind: 'domestic',
          message: 'No import duty applies.',
          origin_country: 'IN',
          destination_country: 'IN',
          hs_chapter: '33',
          hs_description: 'Essential oils',
          currency: 'INR',
          exchange_rate: null,
          steps: [],
          totals: { item: 100, shipping: 0, duty: 0, tax: 0, fees: 0, total: 100 },
          effective_date: '2026-12-01',
          disclaimer: 'Rough estimate.',
          warnings: [],
        },
      },
      'POST /imports/instagram-saved': {
        status: 201,
        body: { id: 9, kind: 'ig_export_import', status: 'queued' },
      },
    })

    const nl = await api.searchNL({ query: 'perfume', filters: { category: 'perfume' } })
    expect(nl.parser).toBe('rules')
    await expect(api.listRecent(5)).resolves.toEqual([])
    await expect(api.recordRecent('entity-1')).resolves.toBeUndefined()
    await expect(api.getDutyMeta()).resolves.toMatchObject({ effective_date: '2026-12-01' })
    await expect(
      api.estimateDuty({
        origin_country: 'IN',
        destination_country: 'IN',
        hs_chapter: '33',
        shipping_scope: 'domestic_only',
        item_value: 100,
        shipping_cost: 0,
        currency: 'INR',
      }),
    ).resolves.toMatchObject({ kind: 'domestic' })
    await expect(api.importInstagramSaved('saved.json', '{}')).resolves.toMatchObject({ id: 9 })

    const sent = calls(fetchMock)
    expect(sent[0].body).toEqual({ query: 'perfume', filters: { category: 'perfume' } })
    expect([...sent[1].url.searchParams]).toEqual([['limit', '5']])
    expect(sent[2].body).toEqual({ entity_id: 'entity-1' })
    expect(sent[5].body).toEqual({ filename: 'saved.json', content: '{}' })
  })
})

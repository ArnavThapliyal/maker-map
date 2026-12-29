import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { calls, entity, mockFetch, renderPage } from '../test/utils'
import { SearchPage } from './SearchPage'

const location = () => screen.getByTestId('location').textContent

describe('SearchPage', () => {
  it('writes the keyword and facets to the URL and searches with them', async () => {
    const fetchMock = mockFetch({ 'GET /entities': { body: [entity()] } })
    const user = userEvent.setup()
    renderPage(<SearchPage />)

    await user.type(screen.getByRole('searchbox'), 'decants')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    await waitFor(() => expect(location()).toBe('/?q=decants'))

    await user.selectOptions(screen.getByLabelText('Shipping scope'), 'domestic')
    await waitFor(() => expect(location()).toBe('/?q=decants&shipping_scope=domestic'))

    await screen.findByRole('button', { name: 'Example Decant Store' })
    const last = calls(fetchMock).at(-1)
    expect(last?.url.searchParams.get('q')).toBe('decants')
    expect(last?.url.searchParams.get('shipping_scope')).toBe('domestic')
  })

  it('clears a facet from the URL when set back to any', async () => {
    mockFetch({ 'GET /entities': { body: [] } })
    const user = userEvent.setup()
    renderPage(<SearchPage />, '/?price_tier=budget&entity=x')
    expect(screen.getByLabelText('Price tier')).toHaveValue('budget')
    await user.selectOptions(screen.getByLabelText('Price tier'), '')
    await waitFor(() => expect(location()).toBe('/?entity=x'))
  })

  it('reads filters from the URL and drops values the API would reject', async () => {
    const fetchMock = mockFetch({ 'GET /entities': { body: [] } })
    renderPage(<SearchPage />, '/?category=perfume&origin_country=in&price_tier=cheap')
    await screen.findByText('No matching records.')
    const params = calls(fetchMock)[0].url.searchParams
    expect(params.get('category')).toBe('perfume')
    expect(params.get('origin_country')).toBe('IN')
    expect(params.has('price_tier')).toBe(false)
  })

  it('shows a loading state, then the cards with their flagged badge', async () => {
    mockFetch({
      'GET /entities': {
        body: [entity({ flags: [{ type: 'wrong_scope', created_at: '2026-12-25T00:00:00Z', status: 'open' }] })],
      },
    })
    renderPage(<SearchPage />)
    expect(screen.getByRole('status')).toHaveTextContent('Loading')
    expect(await screen.findByText('flagged')).toBeInTheDocument()
    expect(screen.getByText('decants, partials')).toBeInTheDocument()
  })

  it('shows an error when the API fails', async () => {
    mockFetch({ 'GET /entities': { status: 500, body: { detail: 'database is locked' } } })
    renderPage(<SearchPage />)
    expect(await screen.findByRole('alert')).toHaveTextContent('database is locked')
  })

  it('runs NL search, shows note and removable pills, and re-runs GET /entities when a pill is removed', async () => {
    const fetchMock = mockFetch({
      'GET /entities': (_body, url) => ({
        body: url.searchParams.has('price_tier')
          ? []
          : [entity({ id: 'fallback-maker', name: 'Midrange Attar House', price_tier: 'mid' })],
      }),
      'GET /recent': { body: [] },
      'POST /search/nl': {
        body: {
          results: [entity({ id: 'nl-maker', name: 'NL Perfume Co', price_tier: 'budget' })],
          applied_filters: {
            q: 'perfume decants',
            entity_type: null,
            category: 'perfume',
            shipping_scope: 'domestic',
            origin_country: 'IN',
            price_tier: 'budget',
            format: null,
          },
          parser: 'rules',
          note: 'No LLM configured; parsed with keyword rules.',
        },
      },
    })
    const user = userEvent.setup()
    renderPage(<SearchPage />)

    await user.click(screen.getByLabelText('Natural language'))
    await user.type(screen.getByRole('searchbox'), 'cheap perfume decants in india')
    await user.click(screen.getByRole('button', { name: 'Search' }))

    expect(await screen.findByRole('button', { name: 'NL Perfume Co' })).toBeInTheDocument()
    expect(screen.getByText('No LLM configured; parsed with keyword rules.')).toBeInTheDocument()
    expect(screen.getByText('Keywords: perfume decants')).toBeInTheDocument()
    expect(screen.getByText('Category: perfume')).toBeInTheDocument()
    expect(screen.getByText('Shipping scope: domestic')).toBeInTheDocument()
    expect(screen.getByText('Origin country: IN')).toBeInTheDocument()
    expect(screen.getByText('Price tier: budget')).toBeInTheDocument()

    const nlCall = calls(fetchMock).find((c) => c.method === 'POST' && c.url.pathname === '/search/nl')
    expect(nlCall?.body).toEqual({ query: 'cheap perfume decants in india', filters: {} })

    await user.click(screen.getByRole('button', { name: 'Remove Price tier filter' }))

    expect(await screen.findByRole('button', { name: 'Midrange Attar House' })).toBeInTheDocument()
    expect(screen.queryByText('Price tier: budget')).not.toBeInTheDocument()
    expect(screen.getByText('Category: perfume')).toBeInTheDocument()

    const entityCalls = calls(fetchMock).filter((c) => c.method === 'GET' && c.url.pathname === '/entities')
    const rerun = entityCalls.at(-1)
    expect(rerun?.url.searchParams.get('q')).toBe('perfume decants')
    expect(rerun?.url.searchParams.get('category')).toBe('perfume')
    expect(rerun?.url.searchParams.get('shipping_scope')).toBe('domestic')
    expect(rerun?.url.searchParams.get('origin_country')).toBe('IN')
    expect(rerun?.url.searchParams.has('price_tier')).toBe(false)
  })

  it('falls back to plain keyword search with a visible notice when NL search fails', async () => {
    const fetchMock = mockFetch({
      'GET /entities': (_body, url) => ({
        body:
          url.searchParams.get('q') === 'wooden bowls'
            ? [entity({ id: 'bowl-maker', name: 'Nordic Woodcraft' })]
            : [],
      }),
      'GET /recent': { body: [] },
      'POST /search/nl': { status: 502, body: { detail: 'LLM gateway down' } },
    })
    const user = userEvent.setup()
    renderPage(<SearchPage />)

    await user.click(screen.getByLabelText('Natural language'))
    await user.type(screen.getByRole('searchbox'), 'wooden bowls')
    await user.click(screen.getByRole('button', { name: 'Search' }))

    expect(await screen.findByRole('button', { name: 'Nordic Woodcraft' })).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent(/Natural-language search failed.*LLM gateway down/i)
    await waitFor(() => expect(location()).toBe('/?q=wooden+bowls'))

    const lastEntities = calls(fetchMock)
      .filter((c) => c.method === 'GET' && c.url.pathname === '/entities')
      .at(-1)
    expect(lastEntities?.url.searchParams.get('q')).toBe('wooden bowls')
  })

  it('shows the recently viewed strip and opens the entity drawer on click', async () => {
    mockFetch({
      'GET /entities': { body: [] },
      'GET /recent': {
        body: [
          entity({ id: 'recent-1', name: 'Scentira', origin_country: 'IN' }),
          entity({ id: 'recent-2', name: 'Veter Atelier', origin_country: 'SE' }),
        ],
      },
    })
    const user = userEvent.setup()
    renderPage(<SearchPage />)

    expect(await screen.findByRole('heading', { name: 'Recently viewed' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Veter Atelier (SE)' }))
    await waitFor(() => expect(location()).toBe('/?entity=veter-atelier'.replace('veter-atelier', 'recent-2')))
  })

  it('ignores a slow NL response if a newer plain/facet search ran while NL was pending', async () => {
    let resolveSlowNl!: (response: Response) => void
    const slowNlPromise = new Promise<Response>((resolve) => {
      resolveSlowNl = resolve
    })

    const fetchMock = vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
      const url = new URL(String(input))
      const method = init?.method ?? 'GET'
      if (method === 'GET' && url.pathname === '/recent') {
        return new Response(JSON.stringify([]), { status: 200, headers: { 'Content-Type': 'application/json' } })
      }
      if (method === 'GET' && url.pathname === '/entities') {
        const list =
          url.searchParams.get('shipping_scope') === 'domestic'
            ? [entity({ id: 'plain-domestic', name: 'Newer Domestic Maker' })]
            : [entity({ id: 'initial', name: 'Initial Maker' })]
        return new Response(JSON.stringify(list), { status: 200, headers: { 'Content-Type': 'application/json' } })
      }
      if (method === 'POST' && url.pathname === '/search/nl') {
        return slowNlPromise
      }
      return new Response(JSON.stringify({ detail: 'unexpected' }), { status: 500 })
    })
    vi.stubGlobal('fetch', fetchMock)

    const user = userEvent.setup()
    renderPage(<SearchPage />)
    expect(await screen.findByRole('button', { name: 'Initial Maker' })).toBeInTheDocument()

    await user.click(screen.getByLabelText('Natural language'))
    await user.type(screen.getByRole('searchbox'), 'slow query')
    await user.click(screen.getByRole('button', { name: 'Search' }))

    // While NL is still pending, user leaves NL mode and picks a facet (plain search)
    await user.click(screen.getByLabelText('Natural language'))
    await user.selectOptions(screen.getByLabelText('Shipping scope'), 'domestic')
    expect(await screen.findByRole('button', { name: 'Newer Domestic Maker' })).toBeInTheDocument()

    // Now the stale slow NL response resolves; it must NOT overwrite the newer facet search
    resolveSlowNl(
      new Response(
        JSON.stringify({
          results: [entity({ id: 'stale-nl', name: 'Stale NL Maker' })],
          applied_filters: {
            q: 'stale',
            entity_type: null,
            category: 'perfume',
            shipping_scope: null,
            origin_country: null,
            price_tier: null,
            format: null,
          },
          parser: 'rules',
          note: 'Stale NL note',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    )

    await Promise.resolve()
    expect(screen.getByRole('button', { name: 'Newer Domestic Maker' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Stale NL Maker' })).not.toBeInTheDocument()
    expect(screen.queryByText('Stale NL note')).not.toBeInTheDocument()
  })

  it('ignores an older NL response when a newer NL search completes first', async () => {
    let resolveFirstNl!: (response: Response) => void
    const firstNlPromise = new Promise<Response>((resolve) => {
      resolveFirstNl = resolve
    })
    let nlCount = 0

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = new URL(String(input))
        const method = init?.method ?? 'GET'
        if (method === 'GET' && url.pathname === '/recent') {
          return new Response(JSON.stringify([]), { status: 200, headers: { 'Content-Type': 'application/json' } })
        }
        if (method === 'GET' && url.pathname === '/entities') {
          return new Response(JSON.stringify([]), { status: 200, headers: { 'Content-Type': 'application/json' } })
        }
        if (method === 'POST' && url.pathname === '/search/nl') {
          nlCount += 1
          if (nlCount === 1) return firstNlPromise
          return new Response(
            JSON.stringify({
              results: [entity({ id: 'nl-2', name: 'Second NL Maker' })],
              applied_filters: {
                q: 'second',
                entity_type: null,
                category: null,
                shipping_scope: null,
                origin_country: null,
                price_tier: null,
                format: null,
              },
              parser: 'rules',
              note: 'Second note',
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          )
        }
        return new Response(JSON.stringify({ detail: 'unexpected' }), { status: 500 })
      }),
    )

    const user = userEvent.setup()
    renderPage(<SearchPage />)

    await user.click(screen.getByLabelText('Natural language'))
    await user.type(screen.getByRole('searchbox'), 'first')
    await user.click(screen.getByRole('button', { name: 'Search' }))

    await user.clear(screen.getByRole('searchbox'))
    await user.type(screen.getByRole('searchbox'), 'second')
    await user.click(screen.getByRole('button', { name: 'Search' }))

    expect(await screen.findByRole('button', { name: 'Second NL Maker' })).toBeInTheDocument()
    expect(screen.getByText('Second note')).toBeInTheDocument()

    resolveFirstNl(
      new Response(
        JSON.stringify({
          results: [entity({ id: 'nl-1', name: 'First NL Maker' })],
          applied_filters: {
            q: 'first',
            entity_type: null,
            category: 'perfume',
            shipping_scope: null,
            origin_country: null,
            price_tier: null,
            format: null,
          },
          parser: 'rules',
          note: 'First note',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    )

    await Promise.resolve()
    expect(screen.getByRole('button', { name: 'Second NL Maker' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'First NL Maker' })).not.toBeInTheDocument()
    expect(screen.queryByText('First note')).not.toBeInTheDocument()
  })

  it('preserves concurrent URL params like ?entity= on NL fallback and pill removal', async () => {
    mockFetch({
      'GET /entities': { body: [] },
      'GET /recent': {
        body: [entity({ id: 'opened-id', name: 'Opened Maker', origin_country: 'IN' })],
      },
      'POST /search/nl': { status: 500, body: { detail: 'nl down' } },
    })
    const user = userEvent.setup()
    renderPage(<SearchPage />)

    await user.click(await screen.findByRole('button', { name: 'Opened Maker (IN)' }))
    await waitFor(() => expect(location()).toBe('/?entity=opened-id'))

    await user.click(screen.getByLabelText('Natural language'))
    await user.type(screen.getByRole('searchbox'), 'attar')
    await user.click(screen.getByRole('button', { name: 'Search' }))

    await waitFor(() => expect(location()).toBe('/?entity=opened-id&q=attar'))
  })

  it('offers more results when a full page comes back, and starts over when a filter changes', async () => {
    const page = (n: number) => Array.from({ length: n }, (_, i) => entity({ id: `e${i}`, name: `Maker ${i}` }))
    const fetchMock = mockFetch({
      'GET /entities': (_body, url) => ({ body: page(Math.min(Number(url.searchParams.get('limit')), 60)) }),
      'GET /recent': { body: [] },
    })
    const user = userEvent.setup()
    renderPage(<SearchPage />)

    await screen.findByRole('button', { name: 'Maker 49' })
    await user.click(screen.getByRole('button', { name: 'Show more' }))

    expect(await screen.findByRole('button', { name: 'Maker 59' })).toBeInTheDocument()
    expect(calls(fetchMock).at(-1)?.url.searchParams.get('limit')).toBe('100')
    expect(screen.queryByRole('button', { name: 'Show more' })).not.toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Price tier'), 'budget')
    await waitFor(() => expect(location()).toBe('/?price_tier=budget'))
  })

  it('keeps the NL sentence when a result opens, and re-runs NL search when a facet changes', async () => {
    const fetchMock = mockFetch({
      'GET /entities': { body: [] },
      'GET /recent': { body: [] },
      'POST /search/nl': {
        body: {
          results: [entity({ id: 'nl-maker', name: 'NL Perfume Co' })],
          applied_filters: {
            q: 'perfume',
            entity_type: null,
            category: null,
            shipping_scope: null,
            origin_country: 'IN',
            price_tier: 'budget',
            format: null,
          },
          parser: 'rules',
          note: null,
        },
      },
    })
    const user = userEvent.setup()
    renderPage(<SearchPage />)
    await user.click(screen.getByLabelText('Natural language'))
    await user.type(screen.getByRole('searchbox'), 'cheap perfume india')
    await user.click(screen.getByRole('button', { name: 'Search' }))

    await user.click(await screen.findByRole('button', { name: 'NL Perfume Co' }))
    await waitFor(() => expect(location()).toBe('/?entity=nl-maker'))
    expect(screen.getByRole('searchbox')).toHaveValue('cheap perfume india')

    await user.selectOptions(screen.getByLabelText('Price tier'), 'premium')

    await waitFor(() => {
      const nlCalls = calls(fetchMock).filter((c) => c.url.pathname === '/search/nl')
      expect(nlCalls.at(-1)?.body).toEqual({ query: 'cheap perfume india', filters: { price_tier: 'premium' } })
    })
    const sentenceAsKeywords = calls(fetchMock).some(
      (c) => c.url.pathname === '/entities' && c.url.searchParams.get('q') === 'cheap perfume india',
    )
    expect(sentenceAsKeywords).toBe(false)
  })
})

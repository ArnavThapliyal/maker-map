import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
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
})

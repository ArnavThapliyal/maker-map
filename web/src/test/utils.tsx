import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { MemoryRouter, useLocation } from 'react-router'
import { vi } from 'vitest'
import type { Entity } from '../api/types'

export interface MockResponse {
  status?: number
  body?: unknown
}

type Handler = (body: unknown, url: URL) => MockResponse

/** Routes keyed by "METHOD /path" (query string excluded). Unmatched requests answer 500. */
export function mockFetch(routes: Record<string, Handler | MockResponse>) {
  const fetchMock = vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
    const url = new URL(String(input))
    const key = `${init?.method ?? 'GET'} ${url.pathname}`
    const route = routes[key]
    const body: unknown = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined
    const result = typeof route === 'function' ? route(body, url) : route
    if (!result) return new Response(JSON.stringify({ detail: `no mock for ${key}` }), { status: 500 })
    const status = result.status ?? 200
    const payload = status === 204 || status === 205 || status === 304 ? null : JSON.stringify(result.body ?? null)
    return new Response(payload, {
      status,
      headers: payload === null ? undefined : { 'Content-Type': 'application/json' },
    })
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

/** The URL key + method of each call, for asserting what the UI sent. */
export function calls(fetchMock: ReturnType<typeof mockFetch>): { method: string; url: URL; body: unknown }[] {
  return fetchMock.mock.calls.map(([input, init]) => ({
    method: init?.method ?? 'GET',
    url: new URL(String(input)),
    body: typeof init?.body === 'string' ? JSON.parse(init.body) : undefined,
  }))
}

function LocationProbe() {
  const location = useLocation()
  return <div data-testid="location">{location.pathname + location.search}</div>
}

export function renderPage(ui: ReactElement, route = '/') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>
        {ui}
        <LocationProbe />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

export function entity(overrides: Partial<Entity> = {}): Entity {
  return {
    id: 'example-decant-store',
    entity_type: 'website_platform',
    name: 'Example Decant Store',
    origin_country: 'IN',
    shipping_scope: 'domestic_only',
    categories: ['perfume'],
    sources: [{ url: 'https://example.net/decants/shipping', retrieved_at: '2026-12-25T00:00:00Z', method: 'site_crawl' }],
    formats: ['decants', 'partials'],
    link_confidence: 0.7,
    flags: [],
    ...overrides,
  }
}

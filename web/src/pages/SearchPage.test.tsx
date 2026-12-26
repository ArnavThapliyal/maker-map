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
})

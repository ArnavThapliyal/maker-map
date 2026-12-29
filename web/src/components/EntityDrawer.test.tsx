import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { DutyEstimateResponse, DutyMeta } from '../api/types'
import { useDrawer } from '../search'
import { calls, entity, mockFetch, renderPage } from '../test/utils'
import { EntityDrawer } from './EntityDrawer'

const META: DutyMeta = {
  effective_date: '2026-12-01',
  disclaimer: 'Rough estimate. Actual duty depends on exact HS code, trade agreements, declared value and the courier.',
  countries: [
    { code: 'IN', name: 'India', currency: 'INR' },
    { code: 'US', name: 'United States', currency: 'USD' },
  ],
  currencies: ['EUR', 'INR', 'USD'],
  chapters: [
    { chapter: '33', description: 'Essential oils and perfumery' },
    { chapter: '94', description: 'Furniture, lighting, prefabricated buildings' },
  ],
  category_chapters: { perfume: '33', furniture: '94' },
}

const ESTIMATE: DutyEstimateResponse = {
  kind: 'estimate',
  message: 'Estimated import charges for India.',
  origin_country: 'SE',
  destination_country: 'IN',
  hs_chapter: '94',
  hs_description: 'Furniture, lighting, prefabricated buildings',
  currency: 'INR',
  exchange_rate: 89.1,
  steps: [
    {
      label: 'Customs value (CIF)',
      detail: '250 EUR + 40 EUR shipping = 290 EUR x 89.1 = 25839 INR',
      amount: 25839,
      source: { label: 'Indian Customs Valuation Rules', url: 'https://cbic.gov.in/valuation' },
    },
    {
      label: 'Import duty',
      detail: '20% MFN average for HS 94',
      amount: 5167.8,
      source: { label: 'World Bank WITS', url: 'https://wits.worldbank.org/' },
    },
  ],
  totals: { item: 22275, shipping: 3564, duty: 5167.8, tax: 5581.22, fees: 500, total: 37088.02 },
  effective_date: '2026-12-01',
  disclaimer: META.disclaimer,
  warnings: [],
}

describe('EntityDrawer', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  it('records a single recent view after the drawer settles and keeps the duty estimator collapsed by default', async () => {
    const fetchMock = mockFetch({
      'GET /entities/swedish-wood': {
        body: entity({
          id: 'swedish-wood',
          name: 'Nordic Woodcraft',
          origin_country: 'SE',
          shipping_scope: 'international',
          categories: ['furniture'],
        }),
      },
      'POST /recent': { status: 204 },
    })
    renderPage(<EntityDrawer />, '/?entity=swedish-wood')

    expect(await screen.findByRole('heading', { name: 'Nordic Woodcraft' })).toBeInTheDocument()
    expect(await screen.findByText('furniture')).toBeInTheDocument()
    await waitFor(() => {
      const recentPosts = calls(fetchMock).filter((c) => c.method === 'POST' && c.url.pathname === '/recent')
      expect(recentPosts).toHaveLength(1)
    })
    await Promise.resolve()
    const recentPosts = calls(fetchMock).filter((c) => c.method === 'POST' && c.url.pathname === '/recent')
    expect(recentPosts).toHaveLength(1)
    expect(recentPosts[0].body).toEqual({ entity_id: 'swedish-wood' })

    const summary = screen.getByText('Import duty estimator')
    const details = summary.closest('details')
    expect(details).not.toBeNull()
    expect(details).not.toHaveAttribute('open')
  })

  it('prefills category chapter, remembers destination in localStorage, and renders estimate steps and totals', async () => {
    window.localStorage.setItem('maker_map_duty_destination', 'US')
    const fetchMock = mockFetch({
      'GET /entities/swedish-wood': {
        body: entity({
          id: 'swedish-wood',
          name: 'Nordic Woodcraft',
          origin_country: 'SE',
          shipping_scope: 'international',
          categories: ['furniture'],
        }),
      },
      'POST /recent': { status: 204 },
      'GET /duty/meta': { body: META },
      'POST /duty/estimate': { body: ESTIMATE },
    })
    const user = userEvent.setup()
    renderPage(<EntityDrawer />, '/?entity=swedish-wood')

    await user.click(await screen.findByText('Import duty estimator'))
    expect(await screen.findByLabelText('Destination country')).toHaveValue('US')
    expect(screen.getByLabelText('Category / HS chapter')).toHaveValue('94')

    await user.selectOptions(screen.getByLabelText('Destination country'), 'IN')
    expect(window.localStorage.getItem('maker_map_duty_destination')).toBe('IN')

    const itemInput = screen.getByLabelText('Item value')
    await user.clear(itemInput)
    await user.type(itemInput, '250')
    const shippingInput = screen.getByLabelText('Shipping')
    await user.clear(shippingInput)
    await user.type(shippingInput, '40')
    await user.click(screen.getByRole('button', { name: 'Estimate duty' }))

    expect(await screen.findByText('Estimated import charges for India.')).toBeInTheDocument()
    expect(screen.getByText('Exchange rate: 1 EUR = 89.1 INR')).toBeInTheDocument()
    expect(screen.getByText(/Customs value \(CIF\):/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Indian Customs Valuation Rules' })).toHaveAttribute(
      'href',
      'https://cbic.gov.in/valuation',
    )
    expect(screen.getByRole('link', { name: 'World Bank WITS' })).toHaveAttribute(
      'href',
      'https://wits.worldbank.org/',
    )
    expect(screen.getByText('37088.02 INR')).toBeInTheDocument()
    expect(screen.getByText('Data effective: 2026-12-01')).toBeInTheDocument()
    expect(screen.getByRole('note')).toHaveTextContent(META.disclaimer)

    const estimateCall = calls(fetchMock).find((c) => c.method === 'POST' && c.url.pathname === '/duty/estimate')
    // The auto-mapped category is sent as a category so the API can add its mapping note.
    expect(estimateCall?.body).toEqual({
      origin_country: 'SE',
      destination_country: 'IN',
      category: 'furniture',
      shipping_scope: 'international',
      item_value: 250,
      shipping_cost: 40,
      currency: 'EUR',
    })
  })

  it("defaults the duty currency to the seller's own currency", async () => {
    mockFetch({
      'GET /entities/e1': {
        body: entity({ id: 'e1', origin_country: 'IN', shipping_scope: 'international', categories: ['perfume'] }),
      },
      'POST /recent': { status: 204 },
      'GET /duty/meta': { body: META },
    })
    const user = userEvent.setup()
    renderPage(<EntityDrawer />, '/?entity=e1')

    await user.click(await screen.findByText('Import duty estimator'))

    expect(await screen.findByLabelText('Currency')).toHaveValue('INR')
  })

  it('requires a non-empty item value before submitting a duty estimate', async () => {
    const fetchMock = mockFetch({
      'GET /entities/e1': {
        body: entity({ id: 'e1', origin_country: 'IN', shipping_scope: 'domestic_only', categories: ['perfume'] }),
      },
      'POST /recent': { status: 204 },
      'GET /duty/meta': { body: META },
    })
    const user = userEvent.setup()
    renderPage(<EntityDrawer />, '/?entity=e1')

    await user.click(await screen.findByText('Import duty estimator'))
    const itemInput = await screen.findByLabelText('Item value')
    await user.clear(itemInput)
    await user.click(screen.getByRole('button', { name: 'Estimate duty' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Enter an item value (0 or greater).')
    expect(calls(fetchMock).filter((c) => c.url.pathname === '/duty/estimate')).toHaveLength(0)
  })

  it.each<{
    kind: DutyEstimateResponse['kind']
    destination: string
    customCode?: string
    message: string
    totals: DutyEstimateResponse['totals']
  }>([
    {
      kind: 'domestic',
      destination: 'IN',
      message: 'No import duty applies for domestic orders.',
      totals: { item: 100, shipping: 10, duty: 0, tax: 0, fees: 0, total: 110 },
    },
    {
      kind: 'not_shipped',
      destination: 'US',
      message: 'This seller ships only within India.',
      totals: null,
    },
    {
      kind: 'unsupported',
      destination: 'OTHER',
      customCode: 'JP',
      message: 'No duty rules available for JP.',
      totals: null,
    },
  ])('renders $kind duty responses cleanly', async ({ kind, destination, customCode, message, totals }) => {
    const expectedDestination = customCode ?? destination
    const fetchMock = mockFetch({
      'GET /entities/e1': {
        body: entity({ id: 'e1', origin_country: 'IN', shipping_scope: 'domestic_only', categories: ['perfume'] }),
      },
      'POST /recent': { status: 204 },
      'GET /duty/meta': { body: META },
      'POST /duty/estimate': {
        body: {
          kind,
          message,
          origin_country: 'IN',
          destination_country: expectedDestination,
          hs_chapter: '33',
          hs_description: 'Essential oils and perfumery',
          currency: 'INR',
          exchange_rate: null,
          steps: [],
          totals,
          effective_date: '2026-12-01',
          disclaimer: META.disclaimer,
          warnings: [],
        },
      },
    })
    const user = userEvent.setup()
    renderPage(<EntityDrawer />, '/?entity=e1')

    await user.click(await screen.findByText('Import duty estimator'))
    await user.selectOptions(await screen.findByLabelText('Destination country'), destination)
    if (customCode) {
      await user.type(screen.getByLabelText('Destination code'), customCode)
    }
    await user.click(await screen.findByRole('button', { name: 'Estimate duty' }))

    expect(await screen.findByText(message)).toBeInTheDocument()
    const estimateCall = calls(fetchMock).find((c) => c.method === 'POST' && c.url.pathname === '/duty/estimate')
    expect(estimateCall?.body).toMatchObject({
      origin_country: 'IN',
      destination_country: expectedDestination,
      shipping_scope: 'domestic_only',
    })
    expect(screen.getByText('Data effective: 2026-12-01')).toBeInTheDocument()
    expect(screen.getByRole('note')).toHaveTextContent(META.disclaimer)
    if (totals) {
      expect(screen.getByText('110.00 INR')).toBeInTheDocument()
    } else {
      expect(screen.queryByText('Duty')).not.toBeInTheDocument()
    }
  })

  it('sends the chosen HS chapter when the pre-filled one is changed', async () => {
    const fetchMock = mockFetch({
      'GET /entities/swedish-wood': {
        body: entity({ id: 'swedish-wood', name: 'Nordic Woodcraft', categories: ['furniture'] }),
      },
      'POST /recent': { status: 204 },
      'GET /duty/meta': { body: META },
      'POST /duty/estimate': { body: ESTIMATE },
    })
    const user = userEvent.setup()
    renderPage(<EntityDrawer />, '/?entity=swedish-wood')

    await user.click(await screen.findByText('Import duty estimator'))
    await user.selectOptions(await screen.findByLabelText('Category / HS chapter'), '33')
    await user.type(screen.getByLabelText('Item value'), '100')
    await user.click(screen.getByRole('button', { name: 'Estimate duty' }))

    await waitFor(() => {
      const estimate = calls(fetchMock).find((c) => c.url.pathname === '/duty/estimate')
      expect(estimate?.body).toMatchObject({ hs_chapter: '33' })
      expect(estimate?.body).not.toHaveProperty('category')
    })
  })

  it('asks for an HS chapter instead of sending an unmapped category', async () => {
    const fetchMock = mockFetch({
      'GET /entities/metal': {
        body: entity({ id: 'metal', name: 'Metal Works', categories: ['metalwork'], shipping_scope: 'international' }),
      },
      'POST /recent': { status: 204 },
      'GET /duty/meta': { body: META },
    })
    const user = userEvent.setup()
    renderPage(<EntityDrawer />, '/?entity=metal')

    await user.click(await screen.findByText('Import duty estimator'))
    await user.type(await screen.findByLabelText('Item value'), '100')
    await user.click(screen.getByRole('button', { name: 'Estimate duty' }))

    expect(await screen.findByText('Select an HS chapter.')).toBeInTheDocument()
    expect(calls(fetchMock).some((c) => c.url.pathname === '/duty/estimate')).toBe(false)
  })

  it('closes only the flag dialog on Escape, then the drawer', async () => {
    mockFetch({
      'GET /entities/example-decant-store': { body: entity() },
      'POST /recent': { status: 204 },
    })
    const user = userEvent.setup()
    renderPage(<EntityDrawer />, '/?entity=example-decant-store')

    await user.click(await screen.findByRole('button', { name: 'Flag this record' }))
    expect(screen.getByRole('heading', { name: 'Flag Example Decant Store' })).toBeInTheDocument()
    await user.keyboard('{Escape}')

    expect(screen.queryByRole('heading', { name: 'Flag Example Decant Store' })).not.toBeInTheDocument()
    expect(screen.getByRole('dialog', { name: 'Entity details' })).toBeInTheDocument()
    expect(screen.getByTestId('location')).toHaveTextContent('?entity=example-decant-store')

    await user.click(screen.getByRole('button', { name: 'Flag this record' }))
    await user.keyboard('{Escape}')
    await user.keyboard('{Escape}')
    expect(screen.getByTestId('location')).not.toHaveTextContent('entity=')
  })

  it('does not reopen the flag dialog when the same record is opened again after Close', async () => {
    mockFetch({
      'GET /entities/example-decant-store': { body: entity() },
      'POST /recent': { status: 204 },
    })
    const consoleError = vi.spyOn(console, 'error')
    const user = userEvent.setup()
    renderPage(
      <>
        <OpenButton id="example-decant-store" />
        <EntityDrawer />
      </>,
      '/?entity=example-decant-store',
    )

    await user.click(await screen.findByRole('button', { name: 'Flag this record' }))
    await user.click(screen.getByRole('button', { name: 'Close details' }))
    await user.click(screen.getByRole('button', { name: 'Open example-decant-store' }))

    expect(await screen.findByRole('button', { name: 'Flag this record' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Flag Example Decant Store' })).not.toBeInTheDocument()
    const duplicateKeys = consoleError.mock.calls.filter((args) => String(args[0]).includes('same key'))
    expect(duplicateKeys).toEqual([])
    consoleError.mockRestore()
  })
})

function OpenButton({ id }: { id: string }) {
  const { open } = useDrawer()
  return (
    <button type="button" onClick={() => open(id)}>
      Open {id}
    </button>
  )
}

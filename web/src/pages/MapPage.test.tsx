import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { MapPoint } from '../map/maplibre'
import { entity, mockFetch, renderPage } from '../test/utils'
import { MapPage } from './MapPage'

const map = vi.hoisted(() => ({
  setPoints: vi.fn<(points: MapPoint[]) => void>(),
  destroy: vi.fn(),
  onSelect: null as ((id: string) => void) | null,
}))

vi.mock('../map/maplibre', () => ({
  mountMap: (_container: HTMLElement, onSelect: (id: string) => void) => {
    map.onSelect = onSelect
    return { setPoints: map.setPoints, destroy: map.destroy }
  },
}))

afterEach(() => {
  vi.clearAllMocks()
})

describe('MapPage', () => {
  const placed = entity({ location: { city: 'Mumbai', lat: 19.08, lng: 72.88 } })
  const unplaced = entity({ id: 'no-place', name: 'No Place Market', shipping_scope: 'international' })

  it('sends entities with coordinates to the map and lists the rest beside it', async () => {
    mockFetch({ 'GET /entities': { body: [placed, unplaced] } })
    renderPage(<MapPage />)

    expect(await screen.findByRole('button', { name: 'No Place Market' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'No location (1)' })).toBeInTheDocument()
    await waitFor(() =>
      expect(map.setPoints).toHaveBeenLastCalledWith([
        { id: 'example-decant-store', name: 'Example Decant Store', lat: 19.08, lng: 72.88, scope: 'domestic_only' },
      ]),
    )
  })

  it('opens the drawer from a map click and from the no-location list', async () => {
    mockFetch({ 'GET /entities': { body: [placed, unplaced] } })
    const user = userEvent.setup()
    renderPage(<MapPage />, '/map?q=perfume')

    map.onSelect?.('example-decant-store')
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/map?q=perfume&entity=example-decant-store'))

    await user.click(await screen.findByRole('button', { name: 'No Place Market' }))
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/map?q=perfume&entity=no-place'))
  })

  it('removes the map on unmount', async () => {
    mockFetch({ 'GET /entities': { body: [] } })
    const { unmount } = renderPage(<MapPage />)
    await screen.findByRole('heading', { name: 'No location (0)' })
    unmount()
    expect(map.destroy).toHaveBeenCalledTimes(1)
  })
})

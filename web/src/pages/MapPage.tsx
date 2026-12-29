import { useEffect, useMemo, useRef } from 'react'
import { useSearchParams } from 'react-router'
import type { Entity } from '../api/types'
import { SearchControls } from '../components/SearchControls'
import { mountMap, type MapHandle, type MapPoint } from '../map/maplibre'
import { MAX_LIMIT, filtersFromParams, useDrawer, useEntitySearch } from '../search'

function toPoint(entity: Entity): MapPoint | null {
  const { lat, lng } = entity.location ?? {}
  if (lat === undefined || lng === undefined) return null
  return { id: entity.id, name: entity.name, lat, lng, scope: entity.shipping_scope }
}

export function MapPage() {
  const [params] = useSearchParams()
  const { open } = useDrawer()
  const { data, isPending, error } = useEntitySearch({ ...filtersFromParams(params), limit: MAX_LIMIT })
  const container = useRef<HTMLDivElement>(null)
  const handle = useRef<MapHandle | null>(null)
  // setSearchParams is not guaranteed stable across navigations; a ref keeps the map from
  // being torn down and rebuilt every time the drawer opens.
  const openRef = useRef(open)
  useEffect(() => {
    openRef.current = open
  })

  useEffect(() => {
    if (!container.current) return
    handle.current = mountMap(container.current, (id) => openRef.current(id))
    return () => {
      handle.current?.destroy()
      handle.current = null
    }
  }, [])

  const { points, unplaced } = useMemo(() => {
    const placed: MapPoint[] = []
    const missing: Entity[] = []
    for (const entity of data ?? []) {
      const point = toPoint(entity)
      if (point) placed.push(point)
      else missing.push(entity)
    }
    return { points: placed, unplaced: missing }
  }, [data])

  useEffect(() => {
    handle.current?.setPoints(points)
  }, [points])

  return (
    <section aria-labelledby="map-title">
      <h1 id="map-title">Map</h1>
      <SearchControls />
      {isPending && <p role="status">Loading…</p>}
      {error && <p role="alert">Could not load records: {error.message}</p>}
      <div className="map-layout">
        <div ref={container} className="map" role="region" aria-label="Map of sellers" />
        <aside aria-labelledby="no-location-title">
          <h2 id="no-location-title">No location ({unplaced.length})</h2>
          <ul className="plain">
            {unplaced.map((e) => (
              <li key={e.id}>
                <button type="button" className="link" onClick={() => open(e.id)}>
                  {e.name}
                </button>
              </li>
            ))}
          </ul>
        </aside>
      </div>
    </section>
  )
}

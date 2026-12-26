// The only module that touches MapLibre. Unit tests mock this file, since MapLibre needs WebGL.
import { type GeoJSONSource, Map, NavigationControl, setWorkerUrl } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import type { FeatureCollection, Point } from 'geojson'

// Under a bundler MapLibre 6 cannot find its worker from import.meta.url, so Vite bundles it.
setWorkerUrl(workerUrl)

export const STYLE_URL = 'https://tiles.openfreemap.org/styles/liberty'

export interface MapPoint {
  id: string
  name: string
  lat: number
  lng: number
  scope: string
}

export interface MapHandle {
  setPoints: (points: MapPoint[]) => void
  destroy: () => void
}

const SOURCE = 'entities'

function logMapError(error: unknown) {
  console.error('Map update failed', error)
}

function toGeoJSON(points: MapPoint[]): FeatureCollection<Point> {
  return {
    type: 'FeatureCollection',
    features: points.map((p) => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [p.lng, p.lat] },
      properties: { id: p.id, name: p.name, scope: p.scope },
    })),
  }
}

export function mountMap(container: HTMLElement, onSelect: (id: string) => void): MapHandle {
  const map = new Map({ container, style: STYLE_URL, center: [20, 20], zoom: 1.3 })
  map.addControl(new NavigationControl(), 'top-right')
  let pending: MapPoint[] = []
  let loaded = false

  map.on('load', () => {
    loaded = true
    map.addSource(SOURCE, { type: 'geojson', data: toGeoJSON(pending), cluster: true, clusterRadius: 40 })
    map.addLayer({
      id: 'clusters',
      type: 'circle',
      source: SOURCE,
      filter: ['has', 'point_count'],
      paint: { 'circle-color': '#4b5563', 'circle-radius': ['step', ['get', 'point_count'], 14, 10, 20, 50, 26] },
    })
    map.addLayer({
      id: 'cluster-count',
      type: 'symbol',
      source: SOURCE,
      filter: ['has', 'point_count'],
      layout: { 'text-field': '{point_count_abbreviated}', 'text-font': ['Noto Sans Regular'], 'text-size': 12 },
      paint: { 'text-color': '#ffffff' },
    })
    map.addLayer({
      id: 'points',
      type: 'circle',
      source: SOURCE,
      filter: ['!', ['has', 'point_count']],
      paint: {
        'circle-radius': 7,
        'circle-stroke-width': 2,
        'circle-stroke-color': '#ffffff',
        'circle-color': ['match', ['get', 'scope'], 'international', '#1d4ed8', 'single_state', '#b45309', '#047857'],
      },
    })
  })

  map.on('click', 'clusters', (event) => {
    const feature = event.features?.[0]
    const source = map.getSource<GeoJSONSource>(SOURCE)
    const clusterId = feature?.properties?.cluster_id
    if (!feature || !source || typeof clusterId !== 'number' || feature.geometry.type !== 'Point') return
    const [lng, lat] = feature.geometry.coordinates
    source
      .getClusterExpansionZoom(clusterId)
      .then((zoom) => map.easeTo({ center: [lng, lat], zoom }))
      .catch(logMapError)
  })

  map.on('click', 'points', (event) => {
    const id = event.features?.[0]?.properties?.id
    if (typeof id === 'string') onSelect(id)
  })

  for (const layer of ['clusters', 'points']) {
    map.on('mouseenter', layer, () => {
      map.getCanvas().style.cursor = 'pointer'
    })
    map.on('mouseleave', layer, () => {
      map.getCanvas().style.cursor = ''
    })
  }

  return {
    setPoints: (points) => {
      pending = points
      if (loaded) map.getSource<GeoJSONSource>(SOURCE)?.setData(toGeoJSON(points)).catch(logMapError)
    },
    destroy: () => map.remove(),
  }
}

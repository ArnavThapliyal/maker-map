import { useState } from 'react'
import { useSearchParams } from 'react-router'
import type { Entity } from '../api/types'
import { EntityResults } from '../components/EntityCard'
import { SearchControls } from '../components/SearchControls'
import { filtersFromParams, useEntitySearch } from '../search'

type Tab = 'international' | 'domestic'

const TABS: { id: Tab; title: string }[] = [
  { id: 'international', title: 'International' },
  { id: 'domestic', title: 'Domestic' },
]

// Domestic stores are grouped by country, then by region for state-limited stores.
function groupByPlace(entities: Entity[], home: string): [string, Entity[]][] {
  const groups = new Map<string, Entity[]>()
  for (const entity of entities) {
    const region = entity.shipping_scope === 'single_state' ? entity.origin_region : undefined
    const place = region ? `${entity.origin_country}, ${region}` : entity.origin_country
    groups.set(place, [...(groups.get(place) ?? []), entity])
  }
  const rank = (place: string) => (home && place.startsWith(home) ? 0 : 1)
  return [...groups.entries()].sort(([a], [b]) => rank(a) - rank(b) || a.localeCompare(b))
}

export function WebsitesPage() {
  const [params, setParams] = useSearchParams()
  const [home, setHome] = useState('')
  const tab: Tab = params.get('tab') === 'domestic' ? 'domestic' : 'international'
  const filters = { ...filtersFromParams(params), entity_type: 'website_platform', shipping_scope: tab } as const
  const { data, isPending, error } = useEntitySearch(filters)

  const select = (next: Tab) =>
    setParams((prev) => {
      const updated = new URLSearchParams(prev)
      updated.set('tab', next)
      return updated
    })

  return (
    <section aria-labelledby="websites-title">
      <h1 id="websites-title">Websites</h1>
      <div role="tablist" aria-label="Shipping scope" className="tabs">
        {TABS.map(({ id, title }) => (
          <button
            key={id}
            type="button"
            role="tab"
            id={`tab-${id}`}
            aria-selected={tab === id}
            aria-controls="websites-panel"
            onClick={() => select(id)}
          >
            {title}
          </button>
        ))}
      </div>
      <div role="tabpanel" id="websites-panel" aria-labelledby={`tab-${tab}`}>
        <p className="hint">
          {tab === 'international'
            ? 'Marketplaces and stores that ship worldwide.'
            : 'Stores that ship only inside their own country or state, so no import costs or customs delays.'}
        </p>
        <SearchControls hidden={['entity_type', 'shipping_scope']} />
        {tab === 'international' || !data || data.length === 0 ? (
          <EntityResults data={data} isPending={isPending} error={error} empty="No websites in this section yet." />
        ) : (
          <>
            <label htmlFor="home-country">Your country (shown first)</label>
            <input
              id="home-country"
              maxLength={2}
              placeholder="IN"
              value={home}
              onChange={(e) => setHome(e.target.value.toUpperCase())}
            />
            {groupByPlace(data, home).map(([place, entities]) => (
              <section key={place} aria-label={place}>
                <h2>{place}</h2>
                <EntityResults data={entities} isPending={false} error={null} />
              </section>
            ))}
          </>
        )}
      </div>
    </section>
  )
}

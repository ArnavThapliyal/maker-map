import { useSearchParams } from 'react-router'
import type { Entity } from '../api/types'
import { hasOpenFlags, label, safeHttpUrl } from '../format'
import { MAX_LIMIT, PAGE_SIZE, limitFromParams, useDrawer, withParam } from '../search'

export function EntityCard({ entity }: { entity: Entity }) {
  const { open } = useDrawer()
  const place = [entity.location?.city, entity.origin_region, entity.origin_country].filter(Boolean).join(', ')
  return (
    <article className="card">
      <h3>
        <button type="button" className="link" onClick={() => open(entity.id)}>
          {entity.name}
        </button>
      </h3>
      <p className="badges">
        <span className="badge">{label(entity.entity_type)}</span>
        <span className={`badge scope-${entity.shipping_scope}`}>{label(entity.shipping_scope)}</span>
        {entity.price_tier && <span className="badge">{entity.price_tier}</span>}
        {hasOpenFlags(entity) && <span className="badge flagged">flagged</span>}
      </p>
      {entity.offering_summary && <p>{entity.offering_summary}</p>}
      <dl className="facts">
        {place && (
          <>
            <dt>Location</dt>
            <dd>{place}</dd>
          </>
        )}
        {entity.handles && entity.handles.length > 0 && (
          <>
            <dt>Handles</dt>
            <dd>{entity.handles.map((h) => `${h.platform}: @${h.username}`).join(', ')}</dd>
          </>
        )}
        {entity.website && (
          <>
            <dt>Website</dt>
            <dd>
              <a href={safeHttpUrl(entity.website)} target="_blank" rel="noreferrer">
                {entity.website}
              </a>
            </dd>
          </>
        )}
        {entity.formats && entity.formats.length > 0 && (
          <>
            <dt>Formats</dt>
            <dd>{entity.formats.map(label).join(', ')}</dd>
          </>
        )}
        {entity.size_options && entity.size_options.length > 0 && (
          <>
            <dt>Sizes</dt>
            <dd>{entity.size_options.join(', ')}</dd>
          </>
        )}
      </dl>
    </article>
  )
}

interface ResultsProps {
  data: Entity[] | undefined
  isPending: boolean
  error: Error | null
  empty?: string
}

export function EntityResults({ data, isPending, error, empty = 'No matching records.' }: ResultsProps) {
  if (isPending) return <p role="status">Loading…</p>
  if (error) return <p role="alert">Could not load records: {error.message}</p>
  if (!data || data.length === 0) return <p>{empty}</p>
  return (
    <div className="cards">
      {data.map((entity) => (
        <EntityCard key={entity.id} entity={entity} />
      ))}
    </div>
  )
}

interface MoreProps {
  /** How many records the current request returned. */
  count: number | undefined
}

/** "Show more" for a list cut off at the request limit; past the API maximum, says so. */
export function MoreResults({ count }: MoreProps) {
  const [params, setParams] = useSearchParams()
  const limit = limitFromParams(params)
  if (count === undefined || count < limit) return null
  if (limit >= MAX_LIMIT) {
    return <p className="hint">Showing the first {MAX_LIMIT} records. Narrow the filters to see the rest.</p>
  }
  return (
    <button type="button" onClick={() => setParams((prev) => withParam(prev, 'limit', String(limit + PAGE_SIZE)))}>
      Show more
    </button>
  )
}

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { Entity } from '../api/types'
import { formatDate, label, safeHttpUrl } from '../format'
import { useDrawer } from '../search'
import { DutyEstimator } from './DutyEstimator'
import { FlagDialog } from './FlagDialog'

function Record({ entity }: { entity: Entity }) {
  const rows: [string, string | undefined][] = [
    ['Entity type', label(entity.entity_type)],
    ['Origin', [entity.origin_region, entity.origin_country].filter(Boolean).join(', ')],
    ['City', entity.location?.city],
    ['Shipping scope', label(entity.shipping_scope)],
    ['Ships to', entity.ships_to?.join(', ')],
    ['Categories', entity.categories.join(', ')],
    ['Formats', entity.formats?.map(label).join(', ')],
    ['Sizes', entity.size_options?.join(', ')],
    ['Price tier', entity.price_tier],
    ['Link confidence', entity.link_confidence?.toFixed(2)],
  ]
  return (
    <>
      {entity.offering_summary && <p>{entity.offering_summary}</p>}
      {entity.bio && <p className="bio">{entity.bio}</p>}
      <dl className="facts">
        {rows
          .filter(([, value]) => value)
          .map(([name, value]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{value}</dd>
            </div>
          ))}
      </dl>
      {entity.website && (
        <p>
          Website:{' '}
          <a href={safeHttpUrl(entity.website)} target="_blank" rel="noreferrer">
            {entity.website}
          </a>
        </p>
      )}
      <h3>Handles</h3>
      {entity.handles?.length ? (
        <ul>
          {entity.handles.map((h) => (
            <li key={`${h.platform}:${h.username}`}>
              {h.platform}:{' '}
              {h.url ? (
                <a href={safeHttpUrl(h.url)} target="_blank" rel="noreferrer">
                  @{h.username}
                </a>
              ) : (
                `@${h.username}`
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p>No handles.</p>
      )}
      <h3>Sources</h3>
      <ul>
        {entity.sources.map((s) => (
          <li key={`${s.url}:${s.retrieved_at}`}>
            <a href={safeHttpUrl(s.url)} target="_blank" rel="noreferrer">
              {s.url}
            </a>{' '}
            ({label(s.method)}, {formatDate(s.retrieved_at)})
          </li>
        ))}
      </ul>
      <h3>Flags</h3>
      {entity.flags?.length ? (
        <ul>
          {entity.flags.map((f, index) => (
            <li key={f.id ?? index}>
              {label(f.type)}: {f.status} ({formatDate(f.created_at)}){f.note ? `: ${f.note}` : ''}
            </li>
          ))}
        </ul>
      ) : (
        <p>No flags.</p>
      )}
    </>
  )
}

export function EntityDrawer() {
  const { entityId, close } = useDrawer()
  const queryClient = useQueryClient()
  const [flagging, setFlagging] = useState(false)
  // Any change of record, closing the drawer included, drops an open flag dialog, so it
  // never reappears on another record or when this one is opened again.
  const [shownId, setShownId] = useState(entityId)
  if (shownId !== entityId) {
    setShownId(entityId)
    setFlagging(false)
  }
  const { data, isPending, error } = useQuery({
    queryKey: ['entity', entityId],
    queryFn: () => api.getEntity(entityId ?? ''),
    enabled: entityId !== null,
  })

  useEffect(() => {
    if (entityId === null) return
    let active = true
    api
      .recordRecent(entityId)
      .then(() => {
        if (active) return queryClient.invalidateQueries({ queryKey: ['recent'] })
      })
      .catch(() => {
        // Ignore view-tracking errors so they do not disrupt viewing the entity.
      })
    return () => {
      active = false
    }
  }, [entityId, queryClient])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      // Escape closes the topmost layer: the flag dialog before the drawer under it.
      if (flagging) setFlagging(false)
      else close()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [close, flagging])

  if (entityId === null) return null

  return (
    <aside className="drawer" role="dialog" aria-label="Entity details">
      <div className="drawer-head">
        <h2>{data?.name ?? entityId}</h2>
        <button type="button" onClick={close} aria-label="Close details">
          Close
        </button>
      </div>
      {isPending && <p role="status">Loading…</p>}
      {error && <p role="alert">Could not load this record: {error.message}</p>}
      {data && (
        <>
          <button type="button" onClick={() => setFlagging(true)}>
            Flag this record
          </button>
          <Record entity={data} />
          <DutyEstimator key={`duty-${data.id}`} entity={data} />
          {flagging && (
            <FlagDialog
              key={`flag-${data.id}`}
              entityId={data.id}
              entityName={data.name}
              onClose={() => setFlagging(false)}
            />
          )}
        </>
      )}
    </aside>
  )
}

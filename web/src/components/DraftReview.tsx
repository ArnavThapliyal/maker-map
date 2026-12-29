import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../api/client'
import type { Entity } from '../api/types'
import { refreshRecords } from '../search'

// Field order follows data/schema/entity.schema.json, so the diff reads like the record.
const FIELDS: (keyof Entity)[] = [
  'id',
  'entity_type',
  'name',
  'handles',
  'origin_country',
  'origin_region',
  'shipping_scope',
  'ships_to',
  'categories',
  'offering_summary',
  'formats',
  'size_options',
  'price_tier',
  'bio',
  'website',
  'location',
  'sources',
  'link_confidence',
]

function show(value: Entity[keyof Entity] | undefined): string {
  // The API stores a missing list as [], while drafts leave it out: both mean "none".
  if (value === undefined || (Array.isArray(value) && value.length === 0)) return '—'
  return typeof value === 'string' ? value : JSON.stringify(value)
}

const DRAFT_POLL_MS = 5000

interface PendingProps {
  /** Quick-Add drafts have no flag; re-verify drafts carry the flag they answer. */
  source: 'quick_add' | 'reverify'
}

export function PendingDrafts({ source }: PendingProps) {
  const [openId, setOpenId] = useState<number | null>(null)
  // Workers submit drafts in the background, so the list refreshes on its own.
  const { data, isPending, error } = useQuery({
    queryKey: ['drafts', 'pending'],
    queryFn: () => api.listDrafts('pending'),
    refetchInterval: DRAFT_POLL_MS,
  })
  if (isPending) return <p role="status">Loading drafts…</p>
  if (error) return <p role="alert">Could not load drafts: {error.message}</p>
  const drafts = data.filter((d) => (source === 'reverify') === (d.flag_id !== null))
  return (
    <>
      {drafts.length === 0 ? (
        <p>No pending drafts.</p>
      ) : (
        <ul className="plain">
          {drafts.map((d) => (
            <li key={d.id}>
              <button type="button" className="link" onClick={() => setOpenId(d.id)}>
                Draft {d.id}: {d.record.name}
              </button>{' '}
              {d.target_entity_id ? `updates ${d.target_entity_id}` : 'new entity'}
              {d.flag_id !== null && ` (flag ${d.flag_id})`}
            </li>
          ))}
        </ul>
      )}
      {openId !== null && <DraftReview key={openId} draftId={openId} onDone={() => setOpenId(null)} />}
    </>
  )
}

function summary(current: Entity | null, targetId: string | null): string {
  if (current) return `Updates ${current.name} (${current.id}). Changed fields are marked.`
  if (targetId) return `The target record ${targetId} no longer exists; approving will fail.`
  return 'New entity: approving creates a new record.'
}

interface Props {
  draftId: number
  onDone: () => void
}

export function DraftReview({ draftId, onDone }: Props) {
  const queryClient = useQueryClient()
  const [note, setNote] = useState('')
  const { data, isPending, error } = useQuery({ queryKey: ['draft', draftId], queryFn: () => api.getDraft(draftId) })

  const refresh = () => refreshRecords(queryClient)
  const approve = useMutation({ mutationFn: () => api.approveDraft(draftId), onSuccess: refresh })
  const reject = useMutation({ mutationFn: () => api.rejectDraft(draftId, note.trim() || undefined), onSuccess: refresh })

  if (isPending) return <p role="status">Loading draft…</p>
  if (error) return <p role="alert">Could not load draft {draftId}: {error.message}</p>

  const { draft, current } = data
  // Approving an update keeps the target's id, whatever id the worker proposed.
  const record = draft.target_entity_id ? { ...draft.record, id: draft.target_entity_id } : draft.record
  const reviewed = approve.isSuccess || reject.isSuccess || draft.status !== 'pending'
  const busy = approve.isPending || reject.isPending
  const failure = approve.error ?? reject.error

  return (
    <section className="draft-review" aria-labelledby={`draft-${draftId}-title`}>
      <h3 id={`draft-${draftId}-title`}>
        Draft {draft.id}: {draft.record.name}
      </h3>
      <p>{summary(current, draft.target_entity_id)}</p>
      <table className="diff">
        <thead>
          <tr>
            <th scope="col">Field</th>
            {current && <th scope="col">Current</th>}
            <th scope="col">Draft</th>
          </tr>
        </thead>
        <tbody>
          {FIELDS.filter((f) => record[f] !== undefined || current?.[f] !== undefined).map((field) => {
            const next = show(record[field])
            const before = current ? show(current[field]) : null
            const changed = current !== null && before !== next
            return (
              <tr key={field} className={changed ? 'changed' : undefined}>
                <th scope="row">
                  {field}
                  {changed && <span className="visually-hidden"> (changed)</span>}
                </th>
                {current && <td>{before}</td>}
                <td>{next}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      {approve.isSuccess && <p role="status">Approved and published as {approve.data.id}.</p>}
      {reject.isSuccess && <p role="status">Rejected.</p>}
      {failure && <p role="alert">{failure.message}</p>}
      {reviewed ? (
        <button type="button" onClick={onDone}>
          Close
        </button>
      ) : (
        <div className="actions">
          <button type="button" disabled={busy} onClick={() => approve.mutate()}>
            Approve
          </button>
          <label htmlFor={`reject-note-${draftId}`}>Rejection note (optional)</label>
          <input id={`reject-note-${draftId}`} value={note} onChange={(e) => setNote(e.target.value)} />
          <button type="button" disabled={busy} onClick={() => reject.mutate()}>
            Reject
          </button>
        </div>
      )}
    </section>
  )
}

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router'
import { api } from '../api/client'
import { FLAG_STATUSES, type FlagRow, type FlagStatus } from '../api/types'
import { PendingDrafts } from '../components/DraftReview'
import { formatDate, label } from '../format'
import { useDrawer } from '../search'

// Dismissing and reopening are the manual actions; resolving happens by approving a draft.
function nextStatus(status: FlagStatus): { to: FlagStatus; text: string } {
  return status === 'open' || status === 'rechecking' ? { to: 'dismissed', text: 'Dismiss' } : { to: 'open', text: 'Reopen' }
}

export function FlagsPage() {
  const [params, setParams] = useSearchParams()
  const { open } = useDrawer()
  const queryClient = useQueryClient()
  const status = FLAG_STATUSES.find((s) => s === params.get('status'))
  const flags = useQuery({ queryKey: ['flags', status ?? 'all'], queryFn: () => api.listFlags(status) })
  const update = useMutation({
    mutationFn: ({ id, to }: { id: number; to: FlagStatus }) => api.setFlagStatus(id, to),
    onSuccess: () =>
      Promise.all(['flags', 'entities', 'entity'].map((key) => queryClient.invalidateQueries({ queryKey: [key] }))),
  })

  const groups = FLAG_STATUSES.map((s) => [s, (flags.data ?? []).filter((f) => f.status === s)] as const).filter(
    ([, items]) => items.length > 0,
  )

  const setStatus = (value: string) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev)
      if (value) next.set('status', value)
      else next.delete('status')
      return next
    })

  const row = (flag: FlagRow) => {
    const action = nextStatus(flag.status)
    return (
      <li key={flag.id}>
        <button type="button" className="link" onClick={() => open(flag.entity_id)}>
          {flag.entity_name}
        </button>{' '}
        flag {flag.id}: {label(flag.type)} ({formatDate(flag.created_at)}){flag.note ? `: ${flag.note}` : ''}{' '}
        <button type="button" disabled={update.isPending} onClick={() => update.mutate({ id: flag.id, to: action.to })}>
          {action.text}
        </button>
      </li>
    )
  }

  return (
    <section aria-labelledby="flags-title">
      <h1 id="flags-title">Flag queue</h1>
      <label htmlFor="flag-status">Status</label>
      <select id="flag-status" value={status ?? ''} onChange={(e) => setStatus(e.target.value)}>
        <option value="">All</option>
        {FLAG_STATUSES.map((s) => (
          <option key={s} value={s}>
            {s}
          </option>
        ))}
      </select>
      {update.error && <p role="alert">Could not update the flag: {update.error.message}</p>}
      {flags.isPending && <p role="status">Loading flags…</p>}
      {flags.error && <p role="alert">Could not load flags: {flags.error.message}</p>}
      {flags.data?.length === 0 && <p>No flags.</p>}
      {groups.map(([s, items]) => (
        <section key={s} aria-label={`${s} flags`}>
          <h2>
            {label(s)} ({items.length})
          </h2>
          <ul className="plain">{items.map(row)}</ul>
        </section>
      ))}
      <h2>Re-verify drafts</h2>
      <PendingDrafts source="reverify" />
    </section>
  )
}

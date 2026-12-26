import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { ApiError, api } from '../api/client'
import type { Job, JsonValue } from '../api/types'
import { PendingDrafts } from '../components/DraftReview'

const POLL_MS = 2000

function field(value: JsonValue, key: string): string | undefined {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return undefined
  const found = value[key]
  return typeof found === 'string' ? found : undefined
}

function isActive(jobs: Job[] | undefined): boolean {
  return (jobs ?? []).some((job) => job.status === 'queued' || job.status === 'running')
}

interface LineError {
  line: string
  message: string
}

// The API reports bad lines as `$.items[N]`, indexed into the non-blank lines that were sent.
function lineErrors(error: Error, items: string[]): LineError[] {
  if (!(error instanceof ApiError) || error.status !== 422) return []
  return error.issues.flatMap((issue) => {
    const match = /^\$\.items\[(\d+)\]$/.exec(issue.path)
    if (!match) return []
    const index = Number(match[1])
    return [{ line: `Line ${index + 1} (${items[index] ?? '?'})`, message: issue.message }]
  })
}

export function QuickAddPage() {
  const queryClient = useQueryClient()
  const [text, setText] = useState('')
  const [sent, setSent] = useState<string[]>([])
  const jobs = useQuery({
    queryKey: ['jobs', 'quick_add'],
    queryFn: () => api.listJobs({ kind: 'quick_add' }),
    refetchInterval: (query) => (isActive(query.state.data) ? POLL_MS : false),
  })
  const add = useMutation({
    mutationFn: (items: string[]) => api.quickAdd(items),
    onSuccess: async () => {
      setText('')
      await queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
  })

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    const items = text
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean)
    if (items.length === 0) return
    setSent(items)
    add.mutate(items)
  }

  const perLine = add.error ? lineErrors(add.error, sent) : []

  return (
    <section aria-labelledby="quick-add-title">
      <h1 id="quick-add-title">Quick-Add inbox</h1>
      <form onSubmit={onSubmit}>
        <label htmlFor="quick-add-items">Handles or URLs, one per line</label>
        <textarea
          id="quick-add-items"
          rows={5}
          value={text}
          placeholder={'@veter.atelier\nscentira.in\nhttps://www.instagram.com/example/'}
          onChange={(e) => setText(e.target.value)}
        />
        <button type="submit" disabled={add.isPending}>
          {add.isPending ? 'Adding…' : 'Add to queue'}
        </button>
      </form>
      {add.isSuccess && <p role="status">Queued {add.data.length} item(s).</p>}
      {add.error && (
        <div role="alert">
          <p>Nothing was queued: {perLine.length > 0 ? 'fix these lines and try again.' : add.error.message}</p>
          {perLine.length > 0 && (
            <ul>
              {perLine.map((e) => (
                <li key={e.line}>
                  {e.line}: {e.message}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <h2>Jobs</h2>
      {jobs.isPending && <p role="status">Loading jobs…</p>}
      {jobs.error && <p role="alert">Could not load jobs: {jobs.error.message}</p>}
      {jobs.data?.length === 0 && <p>No Quick-Add jobs yet.</p>}
      {jobs.data && jobs.data.length > 0 && (
        <table>
          <thead>
            <tr>
              <th scope="col">Job</th>
              <th scope="col">Input</th>
              <th scope="col">Read as</th>
              <th scope="col">Status</th>
              <th scope="col">Outcome</th>
            </tr>
          </thead>
          <tbody>
            {[...jobs.data].reverse().map((job) => (
              <tr key={job.id}>
                <td>{job.id}</td>
                <td>{field(job.payload, 'raw')}</td>
                <td>{field(job.result, 'resolved_kind') ?? field(job.payload, 'input_kind')}</td>
                <td>
                  <span className={`badge status-${job.status}`}>{job.status}</span>
                </td>
                <td>{job.error ?? (job.attempts > 0 ? `${job.attempts} attempt(s)` : '')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h2>Pending drafts</h2>
      <PendingDrafts source="quick_add" />
    </section>
  )
}

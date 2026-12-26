import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type ChangeEvent, type FormEvent } from 'react'
import { ApiError, api, isRecord } from '../api/client'
import type { Job, JsonValue } from '../api/types'
import { PendingDrafts } from '../components/DraftReview'
import { label } from '../format'

const POLL_MS = 2000
const MAX_IG_EXPORT_BYTES = 5 * 1024 * 1024

function field(value: JsonValue, key: string): string | undefined {
  if (!isRecord(value)) return undefined
  const found = value[key]
  return typeof found === 'string' ? found : undefined
}

function notes(value: JsonValue): string[] {
  if (!isRecord(value) || !Array.isArray(value.notes)) return []
  return value.notes.filter((item): item is string => typeof item === 'string')
}

function isActive(jobs: Job[] | undefined): boolean {
  return (jobs ?? []).some((job) => job.status === 'queued' || job.status === 'running')
}

async function listInboxJobs(): Promise<Job[]> {
  const [quickAdd, igImports] = await Promise.all([
    api.listJobs({ kind: 'quick_add' }),
    api.listJobs({ kind: 'ig_export_import' }),
  ])
  const byId = new Map<number, Job>()
  for (const item of [...quickAdd, ...igImports]) {
    if (item.kind === 'quick_add' || item.kind === 'ig_export_import') {
      byId.set(item.id, item)
    }
  }
  return [...byId.values()].sort((a, b) => a.id - b.id)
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
  const [igReadError, setIgReadError] = useState<string | null>(null)
  const jobs = useQuery({
    queryKey: ['jobs', 'inbox'],
    queryFn: listInboxJobs,
    refetchInterval: (query) => (isActive(query.state.data) ? POLL_MS : false),
  })
  const add = useMutation({
    mutationFn: (items: string[]) => api.quickAdd(items),
    onSuccess: async () => {
      setText('')
      await queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
  })
  const importIg = useMutation({
    mutationFn: ({ filename, content }: { filename: string; content: string }) =>
      api.importInstagramSaved(filename, content),
    onMutate: () => {
      setIgReadError(null)
    },
    onSuccess: async () => {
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

  const onIgFileChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const input = event.currentTarget
    const file = input.files?.[0]
    if (!file) return
    const filename = file.name
    const size = file.size
    input.value = ''
    setIgReadError(null)
    importIg.reset()

    if (size > MAX_IG_EXPORT_BYTES) {
      setIgReadError('Could not import IG export: file exceeds 5 MB limit.')
      return
    }

    let content: string
    try {
      content = await file.text()
    } catch (err) {
      const detail = err instanceof Error && err.message ? err.message : 'failed to read file'
      setIgReadError(`Could not read IG export: ${detail}`)
      return
    }

    importIg.mutate({ filename, content })
  }

  const igErrorMessage =
    igReadError ?? (importIg.error ? `Could not import IG export: ${importIg.error.message}` : null)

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

      <div className="ig-import">
        <h2>Import IG Saved export</h2>
        <label htmlFor="ig-export-file">Import IG Saved export (.json or .html)</label>
        <input
          id="ig-export-file"
          type="file"
          accept=".json,.html"
          disabled={importIg.isPending}
          onChange={onIgFileChange}
        />
        {importIg.isPending && <p role="status">Uploading IG export…</p>}
        {importIg.isSuccess && (
          <p role="status">
            Queued IG export job {importIg.data.id} ({field(importIg.data.payload, 'filename') ?? 'export'}).
          </p>
        )}
        {igErrorMessage && <p role="alert">{igErrorMessage}</p>}
      </div>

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
            {[...jobs.data].reverse().map((job) => {
              const jobNotes = notes(job.result)
              const inputText =
                job.kind === 'ig_export_import' ? field(job.payload, 'filename') : field(job.payload, 'raw')
              const kindText =
                field(job.result, 'resolved_kind') ??
                field(job.payload, 'input_kind') ??
                (job.kind === 'ig_export_import' ? label(job.kind) : undefined)
              return (
                <tr key={job.id}>
                  <td>{job.id}</td>
                  <td>{inputText}</td>
                  <td>{kindText}</td>
                  <td>
                    <span className={`badge status-${job.status}`}>{job.status}</span>
                  </td>
                  <td>
                    {job.error ? (
                      job.error
                    ) : jobNotes.length > 0 ? (
                      <ul className="plain">
                        {jobNotes.map((note, index) => (
                          <li key={index}>{note}</li>
                        ))}
                      </ul>
                    ) : job.attempts > 0 ? (
                      `${job.attempts} attempt(s)`
                    ) : (
                      ''
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}

      <h2>Pending drafts</h2>
      <PendingDrafts source="quick_add" />
    </section>
  )
}

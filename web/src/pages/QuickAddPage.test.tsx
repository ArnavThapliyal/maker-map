import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Job } from '../api/types'
import { calls, mockFetch, renderPage } from '../test/utils'
import { QuickAddPage } from './QuickAddPage'

function job(overrides: Partial<Job> = {}): Job {
  return {
    id: 1,
    kind: 'quick_add',
    payload: { input_kind: 'handle', raw: '@veter.atelier', platform: null, username: 'veter.atelier' },
    status: 'queued',
    attempts: 0,
    error: null,
    created_at: '2026-12-26T00:00:00Z',
    updated_at: '2026-12-26T00:00:00Z',
    claimed_by: null,
    lease_expires_at: null,
    result: null,
    ...overrides,
  }
}

describe('QuickAddPage', () => {
  it('shows empty states for jobs and drafts', async () => {
    mockFetch({ 'GET /jobs': { body: [] }, 'GET /drafts': { body: [] } })
    renderPage(<QuickAddPage />)
    expect(await screen.findByText('No Quick-Add jobs yet.')).toBeInTheDocument()
    expect(await screen.findByText('No pending drafts.')).toBeInTheDocument()
  })

  it('sends the non-blank lines and shows the queued job', async () => {
    let jobs: Job[] = []
    const fetchMock = mockFetch({
      'GET /jobs': () => ({ body: jobs }),
      'GET /drafts': { body: [] },
      'POST /quick-add': () => {
        jobs = [job()]
        return { status: 201, body: jobs }
      },
    })
    const user = userEvent.setup()
    renderPage(<QuickAddPage />)
    await screen.findByText('No Quick-Add jobs yet.')

    await user.type(screen.getByLabelText(/one per line/), '  @veter.atelier \n\n')
    await user.click(screen.getByRole('button', { name: 'Add to queue' }))

    expect(await screen.findByText('Queued 1 item(s).')).toBeInTheDocument()
    const row = (await screen.findByText('@veter.atelier')).closest('tr')
    expect(row).not.toBeNull()
    expect(within(row as HTMLElement).getByText('queued')).toBeInTheDocument()
    expect(within(row as HTMLElement).getByText('handle')).toBeInTheDocument()
    expect(calls(fetchMock).find((c) => c.method === 'POST')?.body).toEqual({ items: ['@veter.atelier'] })
    expect(screen.getByLabelText(/one per line/)).toHaveValue('')
  })

  it('maps 422 issues back to the offending lines and keeps the text', async () => {
    mockFetch({
      'GET /jobs': { body: [] },
      'GET /drafts': { body: [] },
      'POST /quick-add': {
        status: 422,
        body: { detail: [{ path: '$.items[1]', message: "'not valid!' is not a handle, social URL or website" }] },
      },
    })
    const user = userEvent.setup()
    renderPage(<QuickAddPage />)
    await user.type(screen.getByLabelText(/one per line/), 'scentira.in\n\nnot valid!')
    await user.click(screen.getByRole('button', { name: 'Add to queue' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Nothing was queued')
    expect(alert).toHaveTextContent("Line 2 (not valid!): 'not valid!' is not a handle, social URL or website")
    expect(screen.getByLabelText(/one per line/)).toHaveValue('scentira.in\n\nnot valid!')
  })

  it('shows failed jobs with their error and the resolved kind from the worker', async () => {
    mockFetch({
      'GET /jobs': {
        body: [
          job({ id: 2, status: 'failed', attempts: 3, error: 'timeout fetching site' }),
          job({ id: 3, status: 'done', attempts: 1, result: { resolved_kind: 'website', evidence: [], notes: [] } }),
        ],
      },
      'GET /drafts': { body: [] },
    })
    renderPage(<QuickAddPage />)
    expect(await screen.findByText('timeout fetching site')).toBeInTheDocument()
    expect(screen.getByText('website')).toBeInTheDocument()
  })

  it('reports a jobs loading error', async () => {
    mockFetch({ 'GET /jobs': { status: 500, body: { detail: 'boom' } }, 'GET /drafts': { body: [] } })
    renderPage(<QuickAddPage />)
    expect(await screen.findByText('Could not load jobs: boom')).toBeInTheDocument()
  })

  it('uploads an IG Saved export file and lists ig_export_import jobs with their result notes', async () => {
    let igJobs: Job[] = []
    const fetchMock = mockFetch({
      'GET /jobs': (_body, url) => ({
        body:
          url.searchParams.get('kind') === 'ig_export_import'
            ? igJobs
            : [job({ id: 1, kind: 'quick_add', status: 'done', attempts: 1 })],
      }),
      'GET /drafts': { body: [] },
      'POST /imports/instagram-saved': () => {
        const created = job({
          id: 10,
          kind: 'ig_export_import',
          payload: { filename: 'saved_posts.json', size: 42 },
          status: 'done',
          attempts: 1,
          result: {
            resolved_kind: null,
            evidence: [],
            notes: ['queued 3 handles', 'skipped 2 links that are not profiles', 'skipped 1 duplicates'],
          },
        })
        igJobs = [created]
        return { status: 201, body: created }
      },
    })
    const user = userEvent.setup()
    renderPage(<QuickAddPage />)

    const fileInput = await screen.findByLabelText(/Import IG Saved export/i)
    const file = new File(['{"saved_saved_media":[]}'], 'saved_posts.json', { type: 'application/json' })
    await user.upload(fileInput, file)

    expect(await screen.findByRole('status')).toHaveTextContent('Queued IG export job 10 (saved_posts.json).')
    const postCall = calls(fetchMock).find((c) => c.method === 'POST' && c.url.pathname === '/imports/instagram-saved')
    expect(postCall?.body).toEqual({ filename: 'saved_posts.json', content: '{"saved_saved_media":[]}' })

    const igRow = (await screen.findByText('saved_posts.json')).closest('tr')
    expect(igRow).not.toBeNull()
    expect(within(igRow as HTMLElement).getByText('ig export import')).toBeInTheDocument()
    expect(within(igRow as HTMLElement).getByText('queued 3 handles')).toBeInTheDocument()
    expect(within(igRow as HTMLElement).getByText('skipped 2 links that are not profiles')).toBeInTheDocument()
    expect(within(igRow as HTMLElement).getByText('skipped 1 duplicates')).toBeInTheDocument()
    expect(screen.getByText('@veter.atelier')).toBeInTheDocument()
  })

  it('shows an error alert when IG Saved export upload fails', async () => {
    mockFetch({
      'GET /jobs': { body: [] },
      'GET /drafts': { body: [] },
      'POST /imports/instagram-saved': { status: 422, body: { detail: 'filename must end in .json or .html' } },
    })
    const user = userEvent.setup({ applyAccept: false })
    renderPage(<QuickAddPage />)

    const fileInput = await screen.findByLabelText(/Import IG Saved export/i)
    const file = new File(['hello'], 'notes.txt', { type: 'text/plain' })
    await user.upload(fileInput, file)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not import IG export: filename must end in .json or .html',
    )
  })

  it('rejects IG Saved export files over 5 MB client-side without calling the API', async () => {
    const fetchMock = mockFetch({ 'GET /jobs': { body: [] }, 'GET /drafts': { body: [] } })
    const user = userEvent.setup()
    renderPage(<QuickAddPage />)

    const fileInput = await screen.findByLabelText(/Import IG Saved export/i)
    const oversized = new File(['{}'], 'huge.json', { type: 'application/json' })
    Object.defineProperty(oversized, 'size', { value: 5 * 1024 * 1024 + 1 })
    await user.upload(fileInput, oversized)

    expect(await screen.findByRole('alert')).toHaveTextContent('file exceeds 5 MB limit')
    expect(calls(fetchMock).filter((c) => c.method === 'POST')).toHaveLength(0)
  })

  it('shows an error message when reading the IG Saved export file fails', async () => {
    const fetchMock = mockFetch({ 'GET /jobs': { body: [] }, 'GET /drafts': { body: [] } })
    const user = userEvent.setup()
    renderPage(<QuickAddPage />)

    const fileInput = await screen.findByLabelText(/Import IG Saved export/i)
    const broken = new File(['{}'], 'broken.json', { type: 'application/json' })
    vi.spyOn(broken, 'text').mockRejectedValueOnce(new Error('permission denied'))
    await user.upload(fileInput, broken)

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not read IG export: permission denied')
    expect(calls(fetchMock).filter((c) => c.method === 'POST')).toHaveLength(0)
  })
})

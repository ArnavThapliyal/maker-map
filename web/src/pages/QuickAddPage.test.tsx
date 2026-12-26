import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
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
})

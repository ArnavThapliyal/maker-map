import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Draft, Entity } from '../api/types'
import { calls, entity, mockFetch, renderPage } from '../test/utils'
import { DraftReview, PendingDrafts } from './DraftReview'

function draft(record: Entity, overrides: Partial<Draft> = {}): Draft {
  return {
    id: 7,
    job_id: 1,
    target_entity_id: null,
    flag_id: null,
    record,
    link_confidence: record.link_confidence ?? null,
    status: 'pending',
    review_note: null,
    created_at: '2026-12-26T00:00:00Z',
    updated_at: '2026-12-26T00:00:00Z',
    ...overrides,
  }
}

const rowFor = (field: string) => screen.getByRole('rowheader', { name: new RegExp(`^${field}`) }).closest('tr')

describe('DraftReview', () => {
  it('marks the fields that differ from the current record', async () => {
    const current = entity()
    const next = entity({ shipping_scope: 'international', link_confidence: 0.9 })
    mockFetch({ 'GET /drafts/7': { body: { draft: draft(next, { target_entity_id: current.id }), current } } })
    renderPage(<DraftReview draftId={7} onDone={vi.fn()} />)

    expect(await screen.findByText(/Updates Example Decant Store/)).toBeInTheDocument()
    expect(rowFor('shipping_scope')).toHaveClass('changed')
    expect(within(rowFor('shipping_scope') as HTMLElement).getByText('domestic_only')).toBeInTheDocument()
    expect(within(rowFor('shipping_scope') as HTMLElement).getByText('international')).toBeInTheDocument()
    expect(rowFor('link_confidence')).toHaveClass('changed')
    expect(rowFor('name')).not.toHaveClass('changed')
  })

  it('does not mark empty lists or the kept target id as changed', async () => {
    const current = entity({ ships_to: [], size_options: [] })
    const { ships_to: _ships, size_options: _sizes, ...rest } = entity({ id: 'worker-proposed-id' })
    mockFetch({ 'GET /drafts/7': { body: { draft: draft(rest, { target_entity_id: current.id }), current } } })
    renderPage(<DraftReview draftId={7} onDone={vi.fn()} />)

    await screen.findByText(/Updates Example Decant Store/)
    expect(rowFor('ships_to')).not.toHaveClass('changed')
    expect(rowFor('size_options')).not.toHaveClass('changed')
    expect(rowFor('id')).not.toHaveClass('changed')
  })

  it('labels a draft with no current record as a new entity', async () => {
    mockFetch({ 'GET /drafts/7': { body: { draft: draft(entity({ id: 'new-one', name: 'New One' })), current: null } } })
    renderPage(<DraftReview draftId={7} onDone={vi.fn()} />)
    expect(await screen.findByText('New entity: approving creates a new record.')).toBeInTheDocument()
    expect(screen.queryAllByRole('columnheader').map((h) => h.textContent)).toEqual(['Field', 'Draft'])
  })

  it('approves the draft and confirms the published id', async () => {
    const fetchMock = mockFetch({
      'GET /drafts/7': { body: { draft: draft(entity()), current: null } },
      'POST /drafts/7/approve': { body: entity() },
    })
    const user = userEvent.setup()
    renderPage(<DraftReview draftId={7} onDone={vi.fn()} />)
    await user.click(await screen.findByRole('button', { name: 'Approve' }))
    expect(await screen.findByText('Approved and published as example-decant-store.')).toBeInTheDocument()
    expect(calls(fetchMock).some((c) => c.method === 'POST' && c.url.pathname === '/drafts/7/approve')).toBe(true)
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
  })

  it('shows the 409 message when approval conflicts', async () => {
    mockFetch({
      'GET /drafts/7': { body: { draft: draft(entity()), current: null } },
      'POST /drafts/7/approve': { status: 409, body: { detail: "entity 'example-decant-store' already exists" } },
    })
    const user = userEvent.setup()
    renderPage(<DraftReview draftId={7} onDone={vi.fn()} />)
    await user.click(await screen.findByRole('button', { name: 'Approve' }))
    expect(await screen.findByRole('alert')).toHaveTextContent("entity 'example-decant-store' already exists")
    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled()
  })

  it('rejects with the optional note', async () => {
    const fetchMock = mockFetch({
      'GET /drafts/7': { body: { draft: draft(entity()), current: null } },
      'POST /drafts/7/reject': (body) => ({ body: draft(entity(), { status: 'rejected', review_note: String(body) }) }),
    })
    const user = userEvent.setup()
    renderPage(<DraftReview draftId={7} onDone={vi.fn()} />)
    await user.type(await screen.findByLabelText('Rejection note (optional)'), 'wrong shop')
    await user.click(screen.getByRole('button', { name: 'Reject' }))
    expect(await screen.findByText('Rejected.')).toBeInTheDocument()
    expect(calls(fetchMock).find((c) => c.method === 'POST')?.body).toEqual({ note: 'wrong shop' })
  })

  it('shows a 404 for a missing draft', async () => {
    mockFetch({ 'GET /drafts/7': { status: 404, body: { detail: 'draft 7 not found' } } })
    renderPage(<DraftReview draftId={7} onDone={vi.fn()} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load draft 7: draft 7 not found')
  })
})

describe('PendingDrafts', () => {
  const drafts = [
    draft(entity({ name: 'From Quick-Add' }), { id: 1 }),
    draft(entity({ name: 'From a flag' }), { id: 2, flag_id: 5, target_entity_id: 'example-decant-store' }),
  ]

  it('lists only Quick-Add drafts in the inbox', async () => {
    mockFetch({ 'GET /drafts': { body: drafts } })
    renderPage(<PendingDrafts source="quick_add" />)
    expect(await screen.findByText('Draft 1: From Quick-Add')).toBeInTheDocument()
    expect(screen.queryByText(/From a flag/)).not.toBeInTheDocument()
  })

  it('lists re-verify drafts with their flag in the flag queue', async () => {
    mockFetch({ 'GET /drafts': { body: drafts } })
    renderPage(<PendingDrafts source="reverify" />)
    expect(await screen.findByText('Draft 2: From a flag')).toBeInTheDocument()
    expect(screen.getByText(/updates example-decant-store \(flag 5\)/)).toBeInTheDocument()
  })
})

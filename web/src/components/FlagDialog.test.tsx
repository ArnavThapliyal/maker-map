import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { calls, mockFetch, renderPage } from '../test/utils'
import { FlagDialog } from './FlagDialog'

const created = {
  flag: {
    id: 4,
    entity_id: 'example-decant-store',
    entity_name: 'Example Decant Store',
    type: 'wrong_scope',
    note: 'ships abroad',
    created_at: '2026-12-26T00:00:00Z',
    status: 'open',
  },
  job: { id: 12, kind: 'reverify', status: 'queued' },
}

describe('FlagDialog', () => {
  it('posts the chosen type and note, then shows the queued job', async () => {
    const fetchMock = mockFetch({ 'POST /entities/example-decant-store/flags': { status: 201, body: created } })
    const user = userEvent.setup()
    renderPage(<FlagDialog entityId="example-decant-store" entityName="Example Decant Store" onClose={vi.fn()} />)

    await user.click(screen.getByLabelText('wrong scope'))
    await user.type(screen.getByLabelText('Note (optional)'), ' ships abroad ')
    await user.click(screen.getByRole('button', { name: 'Submit flag' }))

    expect(await screen.findByRole('status')).toHaveTextContent('A re-verify job is queued (job 12)')
    expect(calls(fetchMock)[0].body).toEqual({ type: 'wrong_scope', note: 'ships abroad' })
    expect(screen.getByRole('button', { name: 'Close' })).toBeInTheDocument()
  })

  it('defaults to wrong_link and sends no note when it is blank', async () => {
    const fetchMock = mockFetch({ 'POST /entities/x/flags': { status: 201, body: created } })
    const user = userEvent.setup()
    renderPage(<FlagDialog entityId="x" entityName="X" onClose={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: 'Submit flag' }))
    await screen.findByRole('status')
    expect(calls(fetchMock)[0].body).toEqual({ type: 'wrong_link' })
  })

  it('shows the error and keeps the form when the entity is gone (404)', async () => {
    mockFetch({ 'POST /entities/x/flags': { status: 404, body: { detail: "entity 'x' not found" } } })
    const user = userEvent.setup()
    renderPage(<FlagDialog entityId="x" entityName="X" onClose={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: 'Submit flag' }))
    expect(await screen.findByRole('alert')).toHaveTextContent("entity 'x' not found")
    expect(screen.getByRole('button', { name: 'Submit flag' })).toBeEnabled()
  })

  it('calls onClose from cancel', async () => {
    mockFetch({})
    const onClose = vi.fn()
    const user = userEvent.setup()
    renderPage(<FlagDialog entityId="x" entityName="X" onClose={onClose} />)
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})

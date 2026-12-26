import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { api } from '../api/client'
import { FLAG_TYPES, type FlagType } from '../api/types'
import { label } from '../format'

interface Props {
  entityId: string
  entityName: string
  onClose: () => void
}

export function FlagDialog({ entityId, entityName, onClose }: Props) {
  const queryClient = useQueryClient()
  const [type, setType] = useState<FlagType>('wrong_link')
  const [note, setNote] = useState('')
  const mutation = useMutation({
    mutationFn: () => api.createFlag(entityId, type, note.trim() || undefined),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['entity', entityId] }),
        queryClient.invalidateQueries({ queryKey: ['entities'] }),
        queryClient.invalidateQueries({ queryKey: ['flags'] }),
      ])
    },
  })

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    mutation.mutate()
  }

  return (
    <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="flag-title">
      <form onSubmit={onSubmit}>
        <h2 id="flag-title">Flag {entityName}</h2>
        {mutation.isSuccess ? (
          <p role="status">Flag saved. A re-verify job is queued (job {mutation.data.job.id}).</p>
        ) : (
          <>
            <fieldset>
              <legend>What is wrong?</legend>
              {FLAG_TYPES.map((value) => (
                <label key={value} className="choice">
                  <input type="radio" name="flag-type" value={value} checked={type === value} onChange={() => setType(value)} />
                  {label(value)}
                </label>
              ))}
            </fieldset>
            <label htmlFor="flag-note">Note (optional)</label>
            <textarea id="flag-note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
            {mutation.isError && <p role="alert">Could not save the flag: {mutation.error.message}</p>}
          </>
        )}
        <div className="actions">
          {!mutation.isSuccess && (
            <button type="submit" disabled={mutation.isPending}>
              {mutation.isPending ? 'Saving…' : 'Submit flag'}
            </button>
          )}
          <button type="button" onClick={onClose}>
            {mutation.isSuccess ? 'Close' : 'Cancel'}
          </button>
        </div>
      </form>
    </div>
  )
}

import type { FormEvent } from 'react'
import { useSearchParams } from 'react-router'
import type { NLSearchRequest } from '../api/types'
import { label } from '../format'
import {
  ENTITY_TYPES,
  FILTER_KEYS,
  FILTER_LABELS,
  PRICE_TIERS,
  SCOPES,
  filtersFromParams,
  withParam,
  type FilterKey,
} from '../search'

interface Props {
  /** Filters the page fixes itself, such as the Websites view's entity type and scope. */
  hidden?: readonly FilterKey[]
  nlMode?: boolean
  onNlModeChange?: (enabled: boolean) => void
  onNlSearch?: (query: string, filters: NonNullable<NLSearchRequest['filters']>) => void
  onPlainSearch?: () => void
}

const OPTIONS: Partial<Record<FilterKey, readonly string[]>> = {
  entity_type: ENTITY_TYPES,
  shipping_scope: SCOPES,
  price_tier: PRICE_TIERS,
}

const PLACEHOLDERS: Partial<Record<FilterKey, string>> = {
  category: 'perfume',
  origin_country: 'IN',
  format: 'decants',
}

export function SearchControls({ hidden = [], nlMode = false, onNlModeChange, onNlSearch, onPlainSearch }: Props) {
  const [params, setParams] = useSearchParams()

  const apply = (form: HTMLFormElement) => {
    onPlainSearch?.()
    const data = new FormData(form)
    setParams((prev) => {
      // New filters start again from the first page.
      let next = withParam(prev, 'limit', null)
      for (const key of FILTER_KEYS) {
        if (hidden.includes(key)) continue
        next = withParam(next, key, String(data.get(key) ?? '').trim() || null)
      }
      return next
    })
  }

  const run = (form: HTMLFormElement) => {
    const data = new FormData(form)
    const rawQ = String(data.get('q') ?? '').trim()
    if (nlMode && onNlSearch && rawQ) {
      const next = new URLSearchParams()
      for (const key of FILTER_KEYS) {
        if (key === 'q' || hidden.includes(key)) continue
        const value = String(data.get(key) ?? '').trim()
        if (value) next.set(key, value)
      }
      const { q: _q, limit: _limit, offset: _offset, ...explicitFilters } = filtersFromParams(next)
      onNlSearch(rawQ, explicitFilters)
      return
    }
    apply(form)
  }

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    run(event.currentTarget)
  }

  // Only the filters, not ?entity= or ?tab=: opening the drawer must not reset what was typed.
  const formKey = FILTER_KEYS.map((key) => params.get(key) ?? '').join('\u0000')

  const facets = FILTER_KEYS.filter((key) => key !== 'q' && !hidden.includes(key))

  return (
    // Remounting on URL change keeps the uncontrolled inputs in step with back/forward navigation.
    <form key={formKey} className="search" role="search" onSubmit={onSubmit}>
      <div className="search-row">
        <label htmlFor="search-q" className="visually-hidden">
          {FILTER_LABELS.q}
        </label>
        <input
          id="search-q"
          name="q"
          type="search"
          placeholder={nlMode ? 'Ask in plain English, e.g. cheap perfume decants in India' : 'Search makers and stores'}
          defaultValue={params.get('q') ?? ''}
        />
        {onNlModeChange && (
          <label className="nl-toggle">
            <input type="checkbox" checked={nlMode} onChange={(e) => onNlModeChange(e.target.checked)} />
            Natural language
          </label>
        )}
        <button type="submit">Search</button>
      </div>
      <fieldset className="facets">
        <legend>Filters</legend>
        {facets.map((key) => {
          const options = OPTIONS[key]
          const id = `facet-${key}`
          return (
            <div key={key} className="facet">
              <label htmlFor={id}>{FILTER_LABELS[key]}</label>
              {options ? (
                <select
                  id={id}
                  name={key}
                  defaultValue={params.get(key) ?? ''}
                  onChange={(e) => {
                    // In natural-language mode a facet change re-runs that search, not a
                    // keyword search for the whole sentence.
                    if (e.currentTarget.form) run(e.currentTarget.form)
                  }}
                >
                  <option value="">Any</option>
                  {options.map((option) => (
                    <option key={option} value={option}>
                      {label(option)}
                    </option>
                  ))}
                </select>
              ) : (
                <input id={id} name={key} placeholder={PLACEHOLDERS[key]} defaultValue={params.get(key) ?? ''} />
              )}
            </div>
          )
        })}
      </fieldset>
    </form>
  )
}

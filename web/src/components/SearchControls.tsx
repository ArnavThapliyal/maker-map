import type { FormEvent } from 'react'
import { useSearchParams } from 'react-router'
import { label } from '../format'
import { ENTITY_TYPES, FILTER_KEYS, PRICE_TIERS, SCOPES, type FilterKey } from '../search'

interface Props {
  /** Filters the page fixes itself, such as the Websites view's entity type and scope. */
  hidden?: readonly FilterKey[]
}

const LABELS: Record<FilterKey, string> = {
  q: 'Keywords',
  entity_type: 'Entity type',
  category: 'Category',
  shipping_scope: 'Shipping scope',
  origin_country: 'Origin country',
  price_tier: 'Price tier',
  format: 'Format',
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

export function SearchControls({ hidden = [] }: Props) {
  const [params, setParams] = useSearchParams()

  const apply = (form: HTMLFormElement) => {
    const data = new FormData(form)
    setParams((prev) => {
      const next = new URLSearchParams(prev)
      for (const key of FILTER_KEYS) {
        if (hidden.includes(key)) continue
        const value = String(data.get(key) ?? '').trim()
        if (value) next.set(key, value)
        else next.delete(key)
      }
      return next
    })
  }

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    apply(event.currentTarget)
  }

  const facets = FILTER_KEYS.filter((key) => key !== 'q' && !hidden.includes(key))

  return (
    // Remounting on URL change keeps the uncontrolled inputs in step with back/forward navigation.
    <form key={params.toString()} className="search" role="search" onSubmit={onSubmit}>
      <div className="search-row">
        <label htmlFor="search-q" className="visually-hidden">
          {LABELS.q}
        </label>
        <input id="search-q" name="q" type="search" placeholder="Search makers and stores" defaultValue={params.get('q') ?? ''} />
        <button type="submit">Search</button>
      </div>
      <fieldset className="facets">
        <legend>Filters</legend>
        {facets.map((key) => {
          const options = OPTIONS[key]
          const id = `facet-${key}`
          return (
            <div key={key} className="facet">
              <label htmlFor={id}>{LABELS[key]}</label>
              {options ? (
                <select id={id} name={key} defaultValue={params.get(key) ?? ''} onChange={(e) => {
                    if (e.currentTarget.form) apply(e.currentTarget.form)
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

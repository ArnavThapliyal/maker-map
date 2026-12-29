import { useMutation, useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { api } from '../api/client'
import type { DutyEstimateResponse, Entity } from '../api/types'
import { label } from '../format'

const DESTINATION_STORAGE_KEY = 'maker_map_duty_destination'

function readSavedDestination(): string {
  try {
    const raw = window.localStorage.getItem(DESTINATION_STORAGE_KEY)
    return raw ? raw.toUpperCase() : ''
  } catch {
    return ''
  }
}

function saveDestination(code: string): void {
  try {
    window.localStorage.setItem(DESTINATION_STORAGE_KEY, code)
  } catch {
    // Ignore storage errors in restricted environments.
  }
}

function findMatchedChapter(
  categories: string[],
  categoryChapters: Record<string, string>,
): { category: string; chapter: string } | null {
  for (const cat of categories) {
    const chapter = categoryChapters[cat] ?? categoryChapters[cat.toLowerCase()]
    if (chapter) return { category: cat, chapter }
  }
  return null
}

function DutyBreakdown({ result, inputCurrency }: { result: DutyEstimateResponse; inputCurrency: string }) {
  return (
    <div className="duty-result">
      <p className="duty-kind">
        <span className={`badge duty-${result.kind}`}>{label(result.kind)}</span>{' '}
        {result.message && <span>{result.message}</span>}
      </p>
      {result.hs_chapter && (
        <p className="hint">
          HS chapter {result.hs_chapter}
          {result.hs_description ? ` — ${result.hs_description}` : ''}
        </p>
      )}
      {result.exchange_rate !== null && (
        <p className="hint">
          Exchange rate: 1 {inputCurrency} = {result.exchange_rate} {result.currency}
        </p>
      )}
      {result.warnings.length > 0 && (
        <ul className="duty-warnings">
          {result.warnings.map((warning, index) => (
            <li key={index}>{warning}</li>
          ))}
        </ul>
      )}
      {result.steps.length > 0 && (
        <ol className="duty-steps">
          {result.steps.map((step, index) => (
            <li key={index}>
              <strong>{step.label}:</strong> {step.detail}
              {step.amount !== null && ` (${step.amount.toFixed(2)} ${result.currency})`}
              {step.source && (
                <>
                  {' '}
                  [
                  <a href={step.source.url} target="_blank" rel="noreferrer">
                    {step.source.label}
                  </a>
                  ]
                </>
              )}
            </li>
          ))}
        </ol>
      )}
      {result.totals && (
        <dl className="facts duty-totals">
          <div>
            <dt>Item</dt>
            <dd>
              {result.totals.item.toFixed(2)} {result.currency}
            </dd>
          </div>
          <div>
            <dt>Shipping</dt>
            <dd>
              {result.totals.shipping.toFixed(2)} {result.currency}
            </dd>
          </div>
          <div>
            <dt>Duty</dt>
            <dd>
              {result.totals.duty.toFixed(2)} {result.currency}
            </dd>
          </div>
          <div>
            <dt>Tax</dt>
            <dd>
              {result.totals.tax.toFixed(2)} {result.currency}
            </dd>
          </div>
          <div>
            <dt>Fees</dt>
            <dd>
              {result.totals.fees.toFixed(2)} {result.currency}
            </dd>
          </div>
          <div>
            <dt>Total</dt>
            <dd>
              <strong>
                {result.totals.total.toFixed(2)} {result.currency}
              </strong>
            </dd>
          </div>
        </dl>
      )}
      <p className="hint duty-effective">Data effective: {result.effective_date}</p>
      <p className="duty-disclaimer" role="note">
        {result.disclaimer}
      </p>
    </div>
  )
}

export function DutyEstimator({ entity }: { entity: Entity }) {
  const [expanded, setExpanded] = useState(false)
  const [destinationChoice, setDestinationChoice] = useState<string>(() => readSavedDestination())
  const [customDestination, setCustomDestination] = useState('')
  const [hsChapterChoice, setHsChapterChoice] = useState<string | null>(null)
  const [currencyChoice, setCurrencyChoice] = useState<string | null>(null)
  const [itemValue, setItemValue] = useState('100')
  const [shippingCost, setShippingCost] = useState('0')
  const [validationError, setValidationError] = useState<string | null>(null)

  const meta = useQuery({
    queryKey: ['duty-meta'],
    queryFn: () => api.getDutyMeta(),
    enabled: expanded,
  })

  const estimate = useMutation({
    mutationFn: api.estimateDuty,
  })

  const matched = meta.data ? findMatchedChapter(entity.categories, meta.data.category_chapters) : null
  const hsChapter = hsChapterChoice ?? matched?.chapter ?? ''
  // Prices on a seller's site are usually in the seller's own currency.
  const originCurrency = meta.data?.countries.find((c) => c.code === entity.origin_country)?.currency
  const defaultCurrency =
    originCurrency && meta.data?.currencies.includes(originCurrency) ? originCurrency : meta.data?.currencies[0]
  const currency = currencyChoice ?? defaultCurrency ?? 'EUR'

  const knownCodes = new Set(meta.data?.countries.map((c) => c.code) ?? [])
  const selectDestination =
    destinationChoice === 'OTHER'
      ? 'OTHER'
      : destinationChoice && knownCodes.has(destinationChoice)
        ? destinationChoice
        : destinationChoice
          ? 'OTHER'
          : (meta.data?.countries[0]?.code ?? 'OTHER')
  const effectiveCustomDestination =
    destinationChoice === 'OTHER'
      ? customDestination
      : destinationChoice && !knownCodes.has(destinationChoice)
        ? destinationChoice
        : customDestination
  const effectiveDestination =
    selectDestination === 'OTHER' ? effectiveCustomDestination.trim().toUpperCase() : selectDestination

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    if (!meta.data) return
    const trimmedItem = itemValue.trim()
    const trimmedShipping = shippingCost.trim()
    if (!/^[A-Z]{2}$/.test(effectiveDestination)) {
      setValidationError('Enter a 2-letter destination country code (e.g. IN).')
      return
    }
    if (!trimmedItem) {
      setValidationError('Enter an item value (0 or greater).')
      return
    }
    const itemNum = Number(trimmedItem)
    const shippingNum = trimmedShipping === '' ? 0 : Number(trimmedShipping)
    if (!Number.isFinite(itemNum) || itemNum < 0 || !Number.isFinite(shippingNum) || shippingNum < 0) {
      setValidationError('Item value and shipping cost must be 0 or greater.')
      return
    }
    // An unmapped category would only come back as a 422, so ask for a chapter instead.
    if (!hsChapter) {
      setValidationError('Select an HS chapter.')
      return
    }
    // Sending the category, not its chapter, keeps the API's note on how rough that mapping is.
    const mappedCategory = hsChapterChoice === null ? matched?.category : undefined
    setValidationError(null)
    saveDestination(effectiveDestination)
    estimate.mutate({
      origin_country: entity.origin_country,
      destination_country: effectiveDestination,
      ...(mappedCategory ? { category: mappedCategory } : { hs_chapter: hsChapter }),
      shipping_scope: entity.shipping_scope,
      item_value: itemNum,
      shipping_cost: shippingNum,
      currency,
    })
  }

  return (
    <details className="duty-estimator" onToggle={(e) => setExpanded(e.currentTarget.open)}>
      <summary>Import duty estimator</summary>
      {expanded && meta.isPending && <p role="status">Loading duty rules…</p>}
      {expanded && meta.error && <p role="alert">Could not load duty rules: {meta.error.message}</p>}
      {meta.data && (
        <>
          <p className="hint">
            Origin: {entity.origin_country} ({label(entity.shipping_scope)})
          </p>
          <form className="duty-form" onSubmit={onSubmit}>
            <div className="duty-field">
              <label htmlFor="duty-dest">Destination country</label>
              <select
                id="duty-dest"
                value={selectDestination}
                onChange={(e) => {
                  const next = e.target.value
                  setDestinationChoice(next)
                  if (next !== 'OTHER') saveDestination(next)
                }}
              >
                {meta.data.countries.map((country) => (
                  <option key={country.code} value={country.code}>
                    {country.name} ({country.code})
                  </option>
                ))}
                <option value="OTHER">Other country code…</option>
              </select>
            </div>
            {selectDestination === 'OTHER' && (
              <div className="duty-field">
                <label htmlFor="duty-dest-custom">Destination code</label>
                <input
                  id="duty-dest-custom"
                  maxLength={2}
                  placeholder="JP"
                  value={effectiveCustomDestination}
                  onChange={(e) => {
                    const next = e.target.value.toUpperCase()
                    setDestinationChoice('OTHER')
                    setCustomDestination(next)
                    if (/^[A-Z]{2}$/.test(next)) saveDestination(next)
                  }}
                />
              </div>
            )}
            <div className="duty-field">
              <label htmlFor="duty-chapter">Category / HS chapter</label>
              <select id="duty-chapter" value={hsChapter} onChange={(e) => setHsChapterChoice(e.target.value)}>
                <option value="">Select HS chapter…</option>
                {meta.data.chapters.map((ch) => (
                  <option key={ch.chapter} value={ch.chapter}>
                    {ch.chapter} — {ch.description}
                  </option>
                ))}
              </select>
            </div>
            <div className="duty-field">
              <label htmlFor="duty-item-value">Item value</label>
              <input
                id="duty-item-value"
                type="number"
                min="0"
                step="any"
                value={itemValue}
                onChange={(e) => setItemValue(e.target.value)}
              />
            </div>
            <div className="duty-field">
              <label htmlFor="duty-shipping">Shipping</label>
              <input
                id="duty-shipping"
                type="number"
                min="0"
                step="any"
                value={shippingCost}
                onChange={(e) => setShippingCost(e.target.value)}
              />
            </div>
            <div className="duty-field">
              <label htmlFor="duty-currency">Currency</label>
              <select id="duty-currency" value={currency} onChange={(e) => setCurrencyChoice(e.target.value)}>
                {meta.data.currencies.map((code) => (
                  <option key={code} value={code}>
                    {code}
                  </option>
                ))}
              </select>
            </div>
            <div className="actions">
              <button type="submit" disabled={estimate.isPending}>
                {estimate.isPending ? 'Estimating…' : 'Estimate duty'}
              </button>
            </div>
          </form>
          {validationError && <p role="alert">{validationError}</p>}
          {estimate.error && <p role="alert">Could not estimate duty: {estimate.error.message}</p>}
          {estimate.data ? (
            <DutyBreakdown result={estimate.data} inputCurrency={estimate.variables?.currency ?? currency} />
          ) : (
            <p className="duty-disclaimer" role="note">
              {meta.data.disclaimer} (Effective: {meta.data.effective_date})
            </p>
          )}
        </>
      )}
    </details>
  )
}

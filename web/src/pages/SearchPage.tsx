import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useSearchParams } from 'react-router'
import { api } from '../api/client'
import type { AppliedFilters, Entity, NLSearchRequest } from '../api/types'
import { EntityResults, MoreResults } from '../components/EntityCard'
import { SearchControls } from '../components/SearchControls'
import { label } from '../format'
import {
  FILTER_KEYS,
  FILTER_LABELS,
  filtersFromParams,
  useDrawer,
  useEntitySearch,
  withParam,
  type FilterKey,
} from '../search'

interface NlState {
  mode: 'results' | 'entities'
  results: Entity[]
  appliedFilters: AppliedFilters
  note: string | null
}

interface NlMutationVars {
  payload: NLSearchRequest
  seq: number
}

function applyFiltersToParams(
  prev: URLSearchParams,
  filters: Partial<Record<FilterKey, string | null | undefined>>,
): URLSearchParams {
  let next = prev
  for (const key of FILTER_KEYS) {
    const value = filters[key]
    next = withParam(next, key, value ? value : null)
  }
  return next
}

function pillValue(key: FilterKey, value: string): string {
  return key === 'entity_type' || key === 'shipping_scope' ? label(value) : value
}

export function SearchPage() {
  const [params, setParams] = useSearchParams()
  const queryClient = useQueryClient()
  const { open } = useDrawer()
  const [nlMode, setNlMode] = useState(false)
  const [nlState, setNlState] = useState<NlState | null>(null)
  const [fallbackNotice, setFallbackNotice] = useState<string | null>(null)
  const [pendingNlSeq, setPendingNlSeq] = useState<number | null>(null)
  const requestSeqRef = useRef(0)

  const updateFilterParams = (filters: Partial<Record<FilterKey, string | null | undefined>>) => {
    setParams((prev) => {
      const next = applyFiltersToParams(prev, filters)
      if (next.toString() === prev.toString()) {
        queueMicrotask(() => void queryClient.invalidateQueries({ queryKey: ['entities'] }))
        return prev
      }
      return next
    })
  }

  const nlSearch = useMutation({
    mutationFn: ({ payload }: NlMutationVars) => api.searchNL(payload),
    onSuccess: (response, { seq }) => {
      if (seq !== requestSeqRef.current) return
      setPendingNlSeq(null)
      setNlState({
        mode: 'results',
        results: response.results,
        appliedFilters: response.applied_filters,
        note: response.note,
      })
    },
    onError: (error, { payload, seq }) => {
      if (seq !== requestSeqRef.current) return
      setPendingNlSeq(null)
      setNlState(null)
      setFallbackNotice(
        `Natural-language search failed (${error.message}); showing keyword search results instead.`,
      )
      updateFilterParams({
        q: payload.query,
        ...payload.filters,
      })
    },
  })

  const isNlPending = pendingNlSeq !== null
  const showingNlResults = nlState?.mode === 'results' && !isNlPending
  const entities = useEntitySearch(filtersFromParams(params), !showingNlResults)
  const recent = useQuery({ queryKey: ['recent'], queryFn: () => api.listRecent(10) })

  const handleNlSearch = (query: string, filters: NonNullable<NLSearchRequest['filters']>) => {
    const seq = requestSeqRef.current + 1
    requestSeqRef.current = seq
    setPendingNlSeq(seq)
    setFallbackNotice(null)
    nlSearch.mutate({ payload: { query, filters }, seq })
  }

  const handlePlainSearch = () => {
    requestSeqRef.current += 1
    setPendingNlSeq(null)
    setNlState(null)
    setFallbackNotice(null)
  }

  const removePill = (key: FilterKey) => {
    if (!nlState) return
    requestSeqRef.current += 1
    setPendingNlSeq(null)
    const nextApplied: AppliedFilters = { ...nlState.appliedFilters, [key]: null }
    setNlState({ ...nlState, mode: 'entities', appliedFilters: nextApplied })
    updateFilterParams(nextApplied)
  }

  const activePills = nlState
    ? FILTER_KEYS.flatMap((key) => {
        const value = nlState.appliedFilters[key]
        return value ? ([[key, value]] as const) : []
      })
    : []

  const resultsData = isNlPending ? undefined : showingNlResults ? nlState.results : entities.data
  const resultsPending = isNlPending || (!showingNlResults && entities.isPending)
  const resultsError = isNlPending || showingNlResults ? null : entities.error

  return (
    <section aria-labelledby="search-title">
      <h1 id="search-title">Search</h1>
      <SearchControls
        nlMode={nlMode}
        onNlModeChange={setNlMode}
        onNlSearch={handleNlSearch}
        onPlainSearch={handlePlainSearch}
      />
      {fallbackNotice && (
        <p role="status" className="hint nl-fallback">
          {fallbackNotice}
        </p>
      )}
      {nlState?.note && <p className="hint nl-note">{nlState.note}</p>}
      {activePills.length > 0 && (
        <ul className="filter-pills" aria-label="Applied filters">
          {activePills.map(([key, value]) => (
            <li key={key} className="pill">
              <span>
                {FILTER_LABELS[key]}: {pillValue(key, value)}
              </span>
              <button
                type="button"
                aria-label={`Remove ${FILTER_LABELS[key]} filter`}
                onClick={() => removePill(key)}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
      {recent.data && recent.data.length > 0 && (
        <section className="recent-strip" aria-labelledby="recent-title">
          <h2 id="recent-title">Recently viewed</h2>
          <ul className="recent-list">
            {recent.data.map((item) => (
              <li key={item.id}>
                <button type="button" className="recent-chip" onClick={() => open(item.id)}>
                  {item.name} ({item.origin_country})
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      <EntityResults data={resultsData} isPending={resultsPending} error={resultsError} />
      {!showingNlResults && !isNlPending && <MoreResults count={entities.data?.length} />}
    </section>
  )
}

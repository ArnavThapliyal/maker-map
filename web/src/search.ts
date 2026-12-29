import { useQuery, type QueryClient } from '@tanstack/react-query'
import { useCallback } from 'react'
import { useSearchParams } from 'react-router'
import { api } from './api/client'
import type { EntityFilters, EntityType, PriceTier, ShippingScope } from './api/types'

export const ENTITY_TYPES: readonly EntityType[] = ['maker', 'website_platform']
export const SCOPES: readonly (ShippingScope | 'domestic')[] = ['international', 'domestic', 'domestic_only', 'single_state']
export const PRICE_TIERS: readonly PriceTier[] = ['budget', 'mid', 'premium']

/** The URL keys that are search filters; any other key (such as `entity`) is UI state. */
export const FILTER_KEYS = ['q', 'entity_type', 'category', 'shipping_scope', 'origin_country', 'price_tier', 'format'] as const
export type FilterKey = (typeof FILTER_KEYS)[number]

export const FILTER_LABELS: Record<FilterKey, string> = {
  q: 'Keywords',
  entity_type: 'Entity type',
  category: 'Category',
  shipping_scope: 'Shipping scope',
  origin_country: 'Origin country',
  price_tier: 'Price tier',
  format: 'Format',
}

function pick<T extends string>(value: string | null, allowed: readonly T[]): T | undefined {
  return allowed.find((item) => item === value)
}

function text(value: string | null): string | undefined {
  const trimmed = value?.trim()
  return trimmed ? trimmed : undefined
}

/** Records per page, and the most GET /entities returns in one call. */
export const PAGE_SIZE = 50
export const MAX_LIMIT = 200

/** The `limit` URL value, kept to whole pages within what the API accepts. */
export function limitFromParams(params: URLSearchParams): number {
  const value = Number(params.get('limit'))
  if (!Number.isInteger(value) || value <= PAGE_SIZE) return PAGE_SIZE
  return Math.min(value, MAX_LIMIT)
}

// Values outside the API's enums are dropped here, so a hand-edited URL can't cause a 422.
export function filtersFromParams(params: URLSearchParams): EntityFilters {
  const country = text(params.get('origin_country'))?.toUpperCase()
  return {
    limit: limitFromParams(params),
    q: text(params.get('q')),
    entity_type: pick(params.get('entity_type'), ENTITY_TYPES),
    category: text(params.get('category')),
    shipping_scope: pick(params.get('shipping_scope'), SCOPES),
    origin_country: country && /^[A-Z]{2}$/.test(country) ? country : undefined,
    price_tier: pick(params.get('price_tier'), PRICE_TIERS),
    format: text(params.get('format')),
  }
}

export function useEntitySearch(filters: EntityFilters, enabled = true) {
  return useQuery({ queryKey: ['entities', filters], queryFn: () => api.listEntities(filters), enabled })
}

// Flags, drafts and entities change together (a flag queues a draft, approving one edits
// the entity and resolves the flag), so every mutation refreshes all of them.
const RECORD_QUERY_KEYS = ['entities', 'entity', 'flags', 'drafts', 'draft', 'recent'] as const

export function refreshRecords(queryClient: QueryClient): Promise<unknown> {
  return Promise.all(RECORD_QUERY_KEYS.map((key) => queryClient.invalidateQueries({ queryKey: [key] })))
}

/** A copy of `prev` with `key` set to `value`, or removed when `value` is null. */
export function withParam(prev: URLSearchParams, key: string, value: string | null): URLSearchParams {
  const next = new URLSearchParams(prev)
  if (value === null) next.delete(key)
  else next.set(key, value)
  return next
}

/** Opens and closes the entity drawer through the `entity` URL key, so it works on every page. */
export function useDrawer() {
  const [params, setParams] = useSearchParams()
  const open = useCallback((id: string) => setParams((prev) => withParam(prev, 'entity', id)), [setParams])
  const close = useCallback(() => setParams((prev) => withParam(prev, 'entity', null)), [setParams])
  return { entityId: params.get('entity'), open, close }
}

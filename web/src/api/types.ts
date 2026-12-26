// Mirrors data/schema/entity.schema.json and the row shapes in
// api/src/maker_map_api/repository.py. Keep both in step with those files.

export type EntityType = 'maker' | 'website_platform'
export type ShippingScope = 'international' | 'domestic_only' | 'single_state'
export type PriceTier = 'budget' | 'mid' | 'premium'
export type FlagType = 'wrong_link' | 'dead_url' | 'wrong_scope' | 'other'
export type FlagStatus = 'open' | 'rechecking' | 'resolved' | 'dismissed'
export type SourceMethod = 'quick_add' | 'web_search' | 'site_crawl' | 'ig_export' | 'manual_fix'
export type JobStatus = 'queued' | 'running' | 'done' | 'failed'
export type DraftStatus = 'pending' | 'approved' | 'rejected'

export const FLAG_TYPES: readonly FlagType[] = ['wrong_link', 'dead_url', 'wrong_scope', 'other']
export const FLAG_STATUSES: readonly FlagStatus[] = ['open', 'rechecking', 'resolved', 'dismissed']

export interface Handle {
  platform: string
  username: string
  url?: string
}

export interface Location {
  city: string
  lat?: number
  lng?: number
}

export interface Source {
  url: string
  retrieved_at: string
  method: SourceMethod
}

export interface EntityFlag {
  id?: number
  type: FlagType
  note?: string
  created_at: string
  status: FlagStatus
}

export interface Entity {
  id: string
  entity_type: EntityType
  name: string
  origin_country: string
  shipping_scope: ShippingScope
  categories: string[]
  sources: Source[]
  handles?: Handle[]
  origin_region?: string
  ships_to?: string[]
  offering_summary?: string
  formats?: string[]
  size_options?: string[]
  price_tier?: PriceTier
  bio?: string
  website?: string
  location?: Location
  link_confidence?: number
  flags?: EntityFlag[]
}

export type JsonValue = string | number | boolean | null | JsonValue[] | { [key: string]: JsonValue }

export interface FlagRow {
  id: number
  entity_id: string
  entity_name: string
  type: FlagType
  note: string | null
  created_at: string
  status: FlagStatus
}

export interface Job {
  id: number
  kind: string
  payload: JsonValue
  status: JobStatus
  attempts: number
  error: string | null
  created_at: string
  updated_at: string
  claimed_by: string | null
  lease_expires_at: string | null
  result: JsonValue
}

export interface Draft {
  id: number
  job_id: number
  target_entity_id: string | null
  flag_id: number | null
  record: Entity
  link_confidence: number | null
  status: DraftStatus
  review_note: string | null
  created_at: string
  updated_at: string
}

export interface DraftDetail {
  draft: Draft
  current: Entity | null
}

export interface FlagCreated {
  flag: FlagRow
  job: Job
}

/** `shipping_scope=domestic` is a filter-only value matching domestic_only and single_state. */
export interface EntityFilters {
  q?: string
  entity_type?: EntityType
  category?: string
  shipping_scope?: ShippingScope | 'domestic'
  origin_country?: string
  price_tier?: PriceTier
  format?: string
  limit?: number
  offset?: number
}

export interface ValidationIssue {
  path: string
  message: string
}

export interface AppliedFilters {
  q: string | null
  entity_type: EntityType | null
  category: string | null
  shipping_scope: ShippingScope | 'domestic' | null
  origin_country: string | null
  price_tier: PriceTier | null
  format: string | null
}

export interface NLSearchRequest {
  query: string
  filters?: Omit<EntityFilters, 'q' | 'limit' | 'offset'>
  limit?: number
  offset?: number
}

export interface NLSearchResponse {
  results: Entity[]
  applied_filters: AppliedFilters
  parser: 'llm' | 'rules'
  note: string | null
}

export interface DutyCountry {
  code: string
  name: string
  currency: string
}

export interface DutyChapter {
  chapter: string
  description: string
}

export interface DutyMeta {
  effective_date: string
  disclaimer: string
  countries: DutyCountry[]
  currencies: string[]
  chapters: DutyChapter[]
  category_chapters: Record<string, string>
}

export interface DutyEstimateRequest {
  origin_country: string
  destination_country: string
  hs_chapter?: string
  category?: string
  shipping_scope?: ShippingScope
  item_value: number
  shipping_cost: number
  currency: string
}

export type DutyEstimateKind = 'estimate' | 'domestic' | 'not_shipped' | 'unsupported'

export interface DutySource {
  label: string
  url: string
}

export interface DutyStep {
  label: string
  detail: string
  amount: number | null
  source: DutySource | null
}

export interface DutyTotals {
  item: number
  shipping: number
  duty: number
  tax: number
  fees: number
  total: number
}

export interface DutyEstimateResponse {
  kind: DutyEstimateKind
  message: string | null
  origin_country: string
  destination_country: string
  hs_chapter: string | null
  hs_description: string | null
  currency: string
  exchange_rate: number | null
  steps: DutyStep[]
  totals: DutyTotals | null
  effective_date: string
  disclaimer: string
  warnings: string[]
}

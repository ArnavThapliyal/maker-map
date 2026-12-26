import type {
  Draft,
  DraftDetail,
  DraftStatus,
  DutyEstimateRequest,
  DutyEstimateResponse,
  DutyMeta,
  Entity,
  EntityFilters,
  FlagCreated,
  FlagRow,
  FlagStatus,
  FlagType,
  Job,
  JobStatus,
  NLSearchRequest,
  NLSearchResponse,
  ValidationIssue,
} from './types'

export const API_URL: string = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

export class ApiError extends Error {
  readonly status: number
  readonly issues: ValidationIssue[]

  constructor(status: number, message: string, issues: ValidationIssue[] = []) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.issues = issues
  }
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

// The API's own checks send {path, message}; FastAPI's request validation sends
// {loc, msg}, where loc starts with "body" or "query". Both become {path, message}.
function toIssue(item: unknown): ValidationIssue | null {
  if (!isRecord(item)) return null
  if (typeof item.path === 'string' && typeof item.message === 'string') {
    return { path: item.path, message: item.message }
  }
  if (Array.isArray(item.loc) && typeof item.msg === 'string') {
    const parts = item.loc.slice(1).map((p) => (typeof p === 'number' ? `[${p}]` : `.${String(p)}`))
    return { path: `$${parts.join('')}`, message: item.msg }
  }
  return null
}

async function toApiError(response: Response): Promise<ApiError> {
  const fallback = `Request failed with status ${response.status}`
  let body: unknown = null
  try {
    body = await response.json()
  } catch (err) {
    if (!(err instanceof SyntaxError)) throw err
    return new ApiError(response.status, fallback)
  }
  const detail = isRecord(body) ? body.detail : undefined
  if (typeof detail === 'string') return new ApiError(response.status, detail)
  if (Array.isArray(detail)) {
    const issues = detail.map(toIssue).filter((i): i is ValidationIssue => i !== null)
    const message = issues.map((i) => `${i.path}: ${i.message}`).join('; ') || fallback
    return new ApiError(response.status, message, issues)
  }
  return new ApiError(response.status, fallback)
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = init?.body ? { 'Content-Type': 'application/json' } : undefined
  const response = await fetch(`${API_URL}${path}`, { ...init, headers })
  if (!response.ok) throw await toApiError(response)
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

function post<T>(path: string, body: unknown, method = 'POST'): Promise<T> {
  return request<T>(path, { method, body: JSON.stringify(body) })
}

function query(params: object): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') search.set(key, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

export const api = {
  listEntities: (filters: EntityFilters = {}) => request<Entity[]>(`/entities${query(filters)}`),
  searchNL: (body: NLSearchRequest) => post<NLSearchResponse>('/search/nl', body),
  getEntity: (id: string) => request<Entity>(`/entities/${encodeURIComponent(id)}`),
  listRecent: (limit?: number) => request<Entity[]>(`/recent${query({ limit })}`),
  recordRecent: (entityId: string) => post<void>('/recent', { entity_id: entityId }),
  getDutyMeta: () => request<DutyMeta>('/duty/meta'),
  estimateDuty: (body: DutyEstimateRequest) => post<DutyEstimateResponse>('/duty/estimate', body),
  createFlag: (entityId: string, type: FlagType, note?: string) =>
    post<FlagCreated>(`/entities/${encodeURIComponent(entityId)}/flags`, note ? { type, note } : { type }),
  listFlags: (status?: FlagStatus) => request<FlagRow[]>(`/flags${query({ status })}`),
  setFlagStatus: (id: number, status: FlagStatus) => post<FlagRow>(`/flags/${id}`, { status }, 'PATCH'),
  quickAdd: (items: string[]) => post<Job[]>('/quick-add', { items }),
  importInstagramSaved: (filename: string, content: string) =>
    post<Job>('/imports/instagram-saved', { filename, content }),
  listJobs: (filters: { kind?: string; status?: JobStatus } = {}) => request<Job[]>(`/jobs${query(filters)}`),
  listDrafts: (status?: DraftStatus) => request<Draft[]>(`/drafts${query({ status })}`),
  getDraft: (id: number) => request<DraftDetail>(`/drafts/${id}`),
  approveDraft: (id: number) => post<Entity>(`/drafts/${id}/approve`, {}),
  rejectDraft: (id: number, note?: string) => post<Draft>(`/drafts/${id}/reject`, note ? { note } : {}),
}

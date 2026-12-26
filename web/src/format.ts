import type { Entity, FlagStatus } from './api/types'

export function label(value: string): string {
  return value.replaceAll('_', ' ')
}

/** A flag still waiting on the user or the worker. */
export function isActiveFlag(status: FlagStatus): boolean {
  return status === 'open' || status === 'rechecking'
}

export function hasOpenFlags(entity: Entity): boolean {
  return (entity.flags ?? []).some((flag) => isActiveFlag(flag.status))
}

export function formatDate(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toISOString().slice(0, 10)
}

import type { Entity } from './api/types'

export function label(value: string): string {
  return value.replaceAll('_', ' ')
}

export function hasOpenFlags(entity: Entity): boolean {
  return (entity.flags ?? []).some((flag) => flag.status === 'open' || flag.status === 'rechecking')
}

export function formatDate(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toISOString().slice(0, 10)
}

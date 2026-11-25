import { useCallback, useMemo, useSyncExternalStore } from 'react'

import { RESULT_FAMILIES, SORT_KEYS, type ReportQuery, type ResultFamily, type SortKey, type SortOrder } from '@/types/report'

export interface DashboardState {
  datasetId: string | null
  /** One breakdown dimension in the UI (the API accepts two); null = campaign level. */
  breakdown: string | null
  /** dimension key -> selected values, sent as ``filter=key:value``. */
  filters: Record<string, string[]>
  campaign: string[]
  objective: string[]
  family: ResultFamily[]
  since: string | null
  until: string | null
  sort: SortKey
  order: SortOrder
}

const STATE_EVENT = 'dashboard-state-change'
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/
// Identifier parameters follow the security policy's strict alphabet.
const DIMENSION_KEY = /^[a-z0-9_]{1,40}$/
const MAX_VALUES = 500

function subscribe(onChange: () => void): () => void {
  window.addEventListener('popstate', onChange)
  window.addEventListener(STATE_EVENT, onChange)
  return () => {
    window.removeEventListener('popstate', onChange)
    window.removeEventListener(STATE_EVENT, onChange)
  }
}

const getSearch = () => window.location.search

function oneOf<T extends string>(value: string | null, allowed: readonly T[], fallback: T): T {
  return value !== null && (allowed as readonly string[]).includes(value) ? (value as T) : fallback
}

const textValues = (values: string[]) =>
  [...new Set(values)].filter((v) => v.length > 0 && v.length <= 512).slice(0, MAX_VALUES)

/** The URL is untrusted input: anything that fails validation falls back to its default. */
export function parseState(search: string): DashboardState {
  const params = new URLSearchParams(search)
  const dataset = params.get('dataset')
  const breakdown = params.get('breakdown')
  const date = (key: string) => {
    const value = params.get(key)
    return value && ISO_DATE.test(value) ? value : null
  }
  const filters: Record<string, string[]> = {}
  for (const expression of params.getAll('filter').slice(0, 50)) {
    const split = expression.indexOf(':')
    const key = expression.slice(0, split)
    const value = expression.slice(split + 1)
    if (split > 0 && DIMENSION_KEY.test(key) && value && value.length <= 512) {
      filters[key] = [...new Set([...(filters[key] ?? []), value])]
    }
  }
  return {
    datasetId: dataset && UUID.test(dataset) ? dataset.toLowerCase() : null,
    breakdown: breakdown && breakdown !== 'none' && DIMENSION_KEY.test(breakdown) ? breakdown : null,
    filters,
    campaign: textValues(params.getAll('campaign')),
    objective: textValues(params.getAll('objective')).slice(0, 20),
    family: [...new Set(params.getAll('family'))].filter((f): f is ResultFamily =>
      (RESULT_FAMILIES as readonly string[]).includes(f),
    ),
    since: date('since'),
    until: date('until'),
    sort: oneOf<SortKey>(params.get('sort'), SORT_KEYS, 'amount_spent'),
    order: oneOf<SortOrder>(params.get('order'), ['asc', 'desc'] as const, 'desc'),
  }
}

export function serializeState(state: DashboardState): string {
  const params = new URLSearchParams()
  if (state.datasetId) params.set('dataset', state.datasetId)
  if (state.breakdown) params.set('breakdown', state.breakdown)
  Object.entries(state.filters).forEach(([key, values]) => values.forEach((value) => params.append('filter', `${key}:${value}`)))
  state.campaign.forEach((c) => params.append('campaign', c))
  state.objective.forEach((o) => params.append('objective', o))
  state.family.forEach((f) => params.append('family', f))
  if (state.since) params.set('since', state.since)
  if (state.until) params.set('until', state.until)
  if (state.sort !== 'amount_spent') params.set('sort', state.sort)
  if (state.order !== 'desc') params.set('order', state.order)
  const search = params.toString()
  return search ? `?${search}` : ''
}

export type StatePatch = Partial<DashboardState>

const EMPTY_FILTERS: StatePatch = {
  breakdown: null, filters: {}, campaign: [], objective: [], family: [], since: null, until: null,
}

/**
 * Dashboard configuration lives in the URL search string, so a view can be bookmarked,
 * shared and navigated with back/forward. Every change is a history entry.
 */
export function useDashboardState() {
  const search = useSyncExternalStore(subscribe, getSearch, getSearch)
  const state = useMemo(() => parseState(search), [search])

  const update = useCallback((patch: StatePatch, { replace = false }: { replace?: boolean } = {}) => {
    const current = parseState(window.location.search)
    const next: DashboardState = { ...current, ...patch }
    // Value filters belong to the breakdown they were picked in; switching view starts clean.
    if (patch.breakdown !== undefined && patch.breakdown !== current.breakdown && patch.filters === undefined) {
      next.filters = {}
    }
    const nextSearch = serializeState(next)
    if (nextSearch === window.location.search) return
    const url = `${window.location.pathname}${nextSearch}${window.location.hash}`
    if (replace) window.history.replaceState(null, '', url)
    else window.history.pushState(null, '', url)
    window.dispatchEvent(new Event(STATE_EVENT))
  }, [])

  const resetFilters = useCallback(() => update({ ...EMPTY_FILTERS, sort: 'amount_spent', order: 'desc' }), [update])

  const query: ReportQuery = useMemo(
    () => ({
      breakdown: state.breakdown ? [state.breakdown] : [],
      filter: Object.entries(state.filters).flatMap(([key, values]) => values.map((value) => `${key}:${value}`)),
      campaign: state.campaign,
      objective: state.objective,
      family: state.family,
      since: state.since,
      until: state.until,
      sort: state.sort,
      order: state.order,
    }),
    [state],
  )

  const hasFilters =
    Object.values(state.filters).some((values) => values.length > 0) ||
    state.campaign.length > 0 ||
    state.objective.length > 0 ||
    state.family.length > 0 ||
    state.since !== null ||
    state.until !== null

  return { state, query, update, resetFilters, hasFilters, emptyFilters: EMPTY_FILTERS }
}

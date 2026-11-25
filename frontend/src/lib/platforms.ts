import type { CostBasis, DimensionInfo, Platform, ResultFamily, UnifiedCampaignRow } from '@/types/report'

export const PLATFORM_LABEL: Record<Platform, string> = {
  all: 'All platforms',
  facebook: 'Facebook',
  instagram: 'Instagram',
  threads: 'Threads',
  audience_network: 'Audience Network',
  whatsapp: 'WhatsApp',
  unknown: 'Unattributed',
}

export const FAMILY_LABEL: Record<ResultFamily, { plural: string; singular: string }> = {
  purchase: { plural: 'Purchases', singular: 'purchase' },
  lead: { plural: 'Leads', singular: 'lead' },
  traffic: { plural: 'Traffic', singular: 'traffic result' },
  engagement: { plural: 'Engagement', singular: 'engagement' },
  awareness: { plural: 'Awareness', singular: 'awareness result' },
  video: { plural: 'Video', singular: 'video result' },
  messaging: { plural: 'Conversations', singular: 'conversation' },
  app: { plural: 'App installs', singular: 'install' },
  conversion: { plural: 'Conversions', singular: 'conversion' },
  other: { plural: 'Other results', singular: 'result' },
  none: { plural: 'No result type', singular: 'result' },
}

/** Most series a stacked chart shows; the validated categorical palette has this many slots. */
export const MAX_SERIES = 5

/** Colour follows the platform, never its rank, so filtering never repaints a survivor. */
export function platformColor(platform: Platform): string {
  return platform === 'all' ? 'var(--highlight)' : `var(--series-${platform})`
}

export function dimensionValueLabel(key: string, value: string): string {
  return key === 'publisher_platform' ? (PLATFORM_LABEL[value as Platform] ?? value) : value
}

/**
 * A stable colour per dimension value: platforms keep their own, other dimensions take the
 * categorical slots in the dataset's value order. More values than slots get no colour
 * (the chart then shows totals per value instead of a stack).
 */
export function dimensionValueColor(dimension: DimensionInfo | undefined, value: string): string | null {
  if (!dimension) return null
  if (dimension.key === 'publisher_platform') return platformColor(value as Platform)
  if (dimension.values.length > MAX_SERIES) return null
  const index = dimension.values.indexOf(value)
  return index >= 0 ? `var(--series-slot-${index + 1})` : null
}

/** The value of the row's breakdown dimension (platform lives in its own field). */
export function rowDimensionValue(row: UnifiedCampaignRow, key: string): string {
  return key === 'publisher_platform' ? row.platform : (row.dimensions[key] ?? 'all')
}

export function costBasisSuffix(basis: CostBasis): string {
  return basis === 'thousand' ? ' / 1k' : ''
}

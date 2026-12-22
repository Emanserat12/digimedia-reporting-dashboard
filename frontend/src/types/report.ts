// Mirrors backend/app/api/v1/schemas.py and the UnifiedCampaignRow contract (data_schema.md §2).

export const PLATFORMS = ['facebook', 'instagram', 'threads', 'audience_network', 'whatsapp', 'unknown'] as const
export type PlatformFilter = (typeof PLATFORMS)[number]
export type Platform = 'all' | PlatformFilter

export const RESULT_FAMILIES = [
  'purchase', 'lead', 'traffic', 'engagement', 'awareness', 'video', 'messaging', 'app', 'conversion', 'other',
] as const
export type ResultFamily = (typeof RESULT_FAMILIES)[number] | 'none'
export type CostBasis = 'result' | 'thousand'

export const SORT_KEYS = [
  'amount_spent', 'impressions', 'reach', 'results', 'frequency', 'cost_per_result', 'ctr', 'cpc', 'link_clicks', 'link_ctr',
] as const
export type SortKey = (typeof SORT_KEYS)[number]
export type SortOrder = 'asc' | 'desc'

export interface ReportQuery {
  breakdown: string[]
  filter: string[]
  campaign: string[]
  objective: string[]
  family: ResultFamily[]
  since: string | null
  until: string | null
  sort: SortKey
  order: SortOrder
}

export interface UnifiedCampaignRow {
  campaign_name: string
  objective: string | null
  platform: Platform
  dimensions: Record<string, string>
  reach: number | null
  impressions: number
  frequency: number | null
  amount_spent: number
  result_type: string
  result_family: ResultFamily
  cost_basis: CostBasis
  results: number | null
  cost_per_result: number | null
  ctr: number
  cpc: number
  link_clicks: number | null
  link_ctr: number | null
  link_cpc: number | null
  extra_metrics: Record<string, number>
  reporting_start: string
  reporting_end: string
  aggregated: boolean
}

export interface AccountTotal {
  reach: number
  impressions: number
  frequency: number
  amount_spent: number
  clicks: number | null
  ctr: number
  cpc: number
  result_type: string
  reporting_start: string
  reporting_end: string
}

export type ReachBasis = 'account_total' | 'single_row' | 'unavailable'

export interface ResultTotal {
  result_type: string
  family: ResultFamily
  cost_basis: CostBasis
  additive: boolean
  results: number | null
  cost_per_result: number | null
  amount_spent: number
}

export interface FamilyTotal {
  family: ResultFamily
  result_types: string[]
  cost_basis: CostBasis
  results: number | null
  cost_per_result: number | null
  amount_spent: number
}

export interface Metrics {
  amount_spent: number
  impressions: number
  clicks: number | null
  ctr: number
  cpc: number
  link_clicks: number | null
  link_ctr: number | null
  link_cpc: number | null
  reach: number | null
  frequency: number | null
  reach_basis: ReachBasis
  results: ResultTotal[]
  families: FamilyTotal[]
  primary_family: ResultFamily | null
  extra_metrics: Record<string, number>
}

export interface BreakdownTotal {
  values: Record<string, string>
  label: string
  metrics: Metrics
}

export interface TimePoint {
  start: string
  end: string
  amount_spent: number
  impressions: number
  clicks: number | null
  ctr: number
  cpc: number
  link_clicks: number | null
}

export interface DimensionInfo {
  key: string
  label: string
  values: string[]
}

export interface MetricInfo {
  key: string
  label: string
  kind: 'count' | 'currency' | 'ratio'
}

export interface ResultTypeInfo {
  result_type: string
  family: ResultFamily
  cost_basis: CostBasis
  additive: boolean
}

export interface DatasetInfo {
  schema_version: number
  dataset_id: string
  account_name: string | null
  expires_at: string
  source_sheet: string | null
  currency: string | null
  clicks_source: 'column' | 'derived_from_cpc_all' | 'unavailable'
  has_link_clicks: boolean
  row_count: number
  campaigns: string[]
  objectives: string[]
  platforms: PlatformFilter[]
  dimensions: DimensionInfo[]
  breakdowns: string[]
  result_types: ResultTypeInfo[]
  families: ResultFamily[]
  extra_metrics: MetricInfo[]
  reporting_start: string
  reporting_end: string
  account_total: AccountTotal | null
  warnings: string[]
  /** False where the server cannot print PDFs (a small host); the download button stays hidden. */
  export_enabled?: boolean
}

export interface ReportResponse {
  schema_version: number
  dataset_id: string
  query: ReportQuery
  currency: string | null
  rows: UnifiedCampaignRow[]
  summary: Metrics
  breakdown_totals: BreakdownTotal[]
  timeseries: TimePoint[]
  granularity: 'daily' | 'period'
}

export interface UploadResponse {
  dataset: DatasetInfo
  report: ReportResponse
}

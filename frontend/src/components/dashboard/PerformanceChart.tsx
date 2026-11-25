import { useMemo, useState, useSyncExternalStore } from 'react'
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'

import { TooltipCard, type TooltipLine } from '@/components/dashboard/ChartTooltip'
import { Panel } from '@/components/dashboard/Panel'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { formatPeriod, formatShortDate, truncate, type Formatters } from '@/lib/format'
import { useReducedMotion } from '@/lib/motion'
import { FAMILY_LABEL, dimensionValueColor, dimensionValueLabel, rowDimensionValue } from '@/lib/platforms'
import type { DatasetInfo, Metrics, ReportResponse, TimePoint, UnifiedCampaignRow } from '@/types/report'

type BarMetric = 'amount_spent' | 'results' | 'impressions' | 'ctr'
type TrendMetric = 'amount_spent' | 'impressions' | 'clicks' | 'ctr'

const TREND_METRICS: { value: TrendMetric; label: string }[] = [
  { value: 'amount_spent', label: 'Spend' },
  { value: 'impressions', label: 'Impressions' },
  { value: 'clicks', label: 'Clicks' },
  { value: 'ctr', label: 'CTR' },
]

const MAX_BARS = 15
const AXIS_TICK = { fill: 'var(--chart-label)', fontSize: 13 }

interface PerformanceChartProps {
  report: ReportResponse
  dataset: DatasetInfo
  fmt: Formatters
}

/**
 * Several reporting periods ⇒ a trend over time. A single period ⇒ a comparison, where each
 * bar (or stacked segment) is exactly one row from the API, so a ratio such as CTR is never summed.
 */
export function PerformanceChart({ report, dataset, fmt }: PerformanceChartProps) {
  return report.timeseries.length > 1 ? <TrendChart report={report} fmt={fmt} /> : <ComparisonChart report={report} dataset={dataset} fmt={fmt} />
}

function formatterFor(metric: BarMetric | TrendMetric, fmt: Formatters): { full: (v: number) => string; axis: (v: number) => string } {
  if (metric === 'amount_spent') return { full: fmt.currency, axis: fmt.currencyCompact }
  if (metric === 'ctr') return { full: fmt.percent, axis: (v) => `${v}%` }
  return { full: fmt.integer, axis: fmt.compact }
}

function MetricToggle<T extends string>({ value, options, onChange }: { value: T; options: { value: T; label: string; disabled?: boolean }[]; onChange: (v: T) => void }) {
  return (
    <ToggleGroup type="single" variant="segmented" size="sm" spacing={0.5} value={value} onValueChange={(v) => v && onChange(v as T)} aria-label="Chart metric">
      {options.map((option) => (
        <ToggleGroupItem key={option.value} value={option.value} disabled={option.disabled}>
          {option.label}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  )
}

/** Marks grow in once the panel has arrived; off entirely under reduced motion. */
function useChartMotion() {
  const reduced = useReducedMotion()
  return reduced
    ? { isAnimationActive: false }
    : { isAnimationActive: true, animationBegin: 300, animationDuration: 800, animationEasing: 'ease-out' as const }
}

function TrendChart({ report, fmt }: { report: ReportResponse; fmt: Formatters }) {
  const [metric, setMetric] = useState<TrendMetric>('amount_spent')
  const chartMotion = useChartMotion()
  const { full, axis } = formatterFor(metric, fmt)
  const clicksMissing = metric === 'clicks' && report.timeseries.some((point) => point.clicks === null)

  return (
    <Panel
      className="h-full"
      bodyClassName="h-80"
      title="Performance trend"
      description={`${report.granularity === 'daily' ? 'Daily' : 'Per reporting period'} totals for the current selection`}
      action={<MetricToggle value={metric} options={TREND_METRICS} onChange={setMetric} />}
    >
        {clicksMissing ? (
          <p className="text-sm text-muted-foreground">This export has no click data.</p>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={report.timeseries} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
              <XAxis dataKey="start" tickFormatter={formatShortDate} tick={AXIS_TICK} stroke="var(--chart-axis)" tickLine={false} minTickGap={24} />
              <YAxis tickFormatter={axis} tick={AXIS_TICK} stroke="var(--chart-axis)" axisLine={false} tickLine={false} width={64} />
              <Tooltip
                cursor={{ stroke: 'var(--chart-axis)' }}
                content={({ active, payload }) => {
                  const point = payload?.[0]?.payload as TimePoint | undefined
                  if (!active || !point) return null
                  const value = point[metric]
                  return <TooltipCard title={formatPeriod(point.start, point.end)} lines={[{ label: TREND_METRICS.find((m) => m.value === metric)?.label ?? '', value: value === null ? '—' : full(value), color: 'var(--highlight)' }]} />
                }}
              />
              <Area type="monotone" dataKey={metric} stroke="var(--highlight)" strokeWidth={2} fill="var(--highlight)" fillOpacity={0.08} activeDot={{ r: 4, stroke: 'var(--card)', strokeWidth: 2 }} {...chartMotion} />
            </AreaChart>
          </ResponsiveContainer>
        )}
    </Panel>
  )
}

/** One line per label, truncated, so long campaign names never wrap into the next bar's row. */
const WIDE = '(min-width: 640px)'

/** Phones get a narrower label column, so the bars keep most of the width. */
function useWideChart(): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const query = window.matchMedia(WIDE)
      query.addEventListener('change', onChange)
      return () => query.removeEventListener('change', onChange)
    },
    () => window.matchMedia(WIDE).matches,
    () => true,
  )
}

function CategoryTick({ x = 0, y = 0, payload, max = 25 }: { x?: number; y?: number; payload?: { value: string }; max?: number }) {
  const value = payload?.value ?? ''
  return (
    <text x={x - 10} y={y} dy={4} textAnchor="end" fill="var(--secondary-foreground)" fontSize={13}>
      <title>{value}</title>
      {truncate(value, max)}
    </text>
  )
}

interface Datum {
  label: string
  total: number
  segments: Record<string, number>
}

function rowValue(row: UnifiedCampaignRow, metric: BarMetric): number {
  return metric === 'results' ? (row.results ?? 0) : row[metric]
}

function totalValue(metrics: Metrics, metric: BarMetric): number {
  if (metric !== 'results') return metrics[metric]
  return metrics.families.find((f) => f.family === metrics.primary_family)?.results ?? 0
}

function ComparisonChart({ report, dataset, fmt }: PerformanceChartProps) {
  const breakdown = report.query.breakdown[0] ?? null
  const dimension = dataset.dimensions.find((d) => d.key === breakdown)
  // Stack campaign bars by breakdown value only when every value has a validated colour.
  const stacked = Boolean(dimension && dimension.values.every((value) => dimensionValueColor(dimension, value)))
  const perValue = Boolean(breakdown) && !stacked
  const [chosen, setChosen] = useState<BarMetric>('amount_spent')
  const chartMotion = useChartMotion()
  const wide = useWideChart()
  // CTR is a ratio: segments cannot be stacked into a campaign CTR.
  const metric: BarMetric = stacked && chosen === 'ctr' ? 'amount_spent' : chosen
  const { full, axis } = formatterFor(metric, fmt)
  const primary = report.summary.primary_family
  const resultsLabel = primary ? FAMILY_LABEL[primary].plural : 'Results'

  const { data, series, hidden } = useMemo(() => {
    let items: Datum[]
    if (perValue && breakdown) {
      items = report.breakdown_totals.map((total) => ({
        label: dimensionValueLabel(breakdown, total.values[breakdown] ?? total.label),
        total: totalValue(total.metrics, metric),
        segments: {},
      }))
    } else {
      const byCampaign = new Map<string, Datum>()
      for (const row of report.rows) {
        if (metric === 'results' && row.result_family !== primary) continue
        const datum = byCampaign.get(row.campaign_name) ?? { label: row.campaign_name, total: 0, segments: {} }
        const value = rowValue(row, metric)
        if (stacked && breakdown) {
          const key = rowDimensionValue(row, breakdown)
          datum.segments[key] = (datum.segments[key] ?? 0) + value
        }
        datum.total += value
        byCampaign.set(row.campaign_name, datum)
      }
      items = [...byCampaign.values()]
    }
    const sorted = items.sort((a, b) => b.total - a.total)
    const present = stacked && dimension ? dimension.values.filter((v) => sorted.some((d) => d.segments[v] !== undefined)) : []
    return { data: sorted.slice(0, MAX_BARS), series: present, hidden: Math.max(0, sorted.length - MAX_BARS) }
  }, [report, metric, stacked, perValue, breakdown, dimension, primary])

  const height = Math.max(220, data.length * 44 + 40)
  const period = report.rows[0] ? formatPeriod(report.rows[0].reporting_start, report.rows[0].reporting_end) : ''
  const title = !dimension ? 'Campaign comparison' : perValue ? `By ${dimension.label.toLowerCase()}` : `Campaigns by ${dimension.label.toLowerCase()}`
  const metricLabel = (m: BarMetric) => (m === 'amount_spent' ? 'Spend' : m === 'results' ? resultsLabel : m === 'ctr' ? 'CTR' : 'Impressions')
  const options: { value: BarMetric; label: string; disabled?: boolean }[] = [
    { value: 'amount_spent', label: 'Spend' },
    { value: 'results', label: resultsLabel, disabled: !primary },
    { value: 'impressions', label: 'Impressions' },
    { value: 'ctr', label: 'CTR', disabled: stacked },
  ]

  return (
    <Panel
      className="h-full"
      bodyClassName="space-y-4"
      title={title}
      description={`${period ? `${period} · ` : ''}Ranked by ${metricLabel(metric).toLowerCase()}`}
      action={<MetricToggle value={metric} options={options} onChange={setChosen} />}
    >
        {stacked && dimension && series.length > 1 && (
          <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground" aria-label="Legend">
            {series.map((value) => (
              <li key={value} className="flex items-center gap-1.5">
                <span aria-hidden className="size-2.5 rounded-[3px]" style={{ backgroundColor: dimensionValueColor(dimension, value) ?? undefined }} />
                {dimensionValueLabel(dimension.key, value)}
              </li>
            ))}
          </ul>
        )}
        {data.length === 0 ? (
          <p className="text-sm text-muted-foreground">No rows carry {metricLabel(metric).toLowerCase()} in this selection.</p>
        ) : (
          <div style={{ height }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data} layout="vertical" margin={{ top: 0, right: stacked ? 16 : wide ? 96 : 76, bottom: 0, left: 0 }} barCategoryGap="26%">
                {stacked && <CartesianGrid horizontal={false} stroke="var(--chart-grid)" />}
                <XAxis type="number" hide={!stacked} tickFormatter={axis} tick={AXIS_TICK} stroke="var(--chart-axis)" tickLine={false} />
                <YAxis type="category" dataKey="label" width={wide ? 210 : 112} tick={<CategoryTick max={wide ? 25 : 13} />} axisLine={false} tickLine={false} interval={0} />
                <Tooltip
                  cursor={{ fill: 'var(--muted)' }}
                  content={({ active, payload }) => {
                    const datum = payload?.[0]?.payload as Datum | undefined
                    if (!active || !datum || !dimension) {
                      return active && datum ? <TooltipCard title={datum.label} lines={[{ label: metricLabel(metric), value: full(datum.total), color: 'var(--highlight)' }]} /> : null
                    }
                    const lines: TooltipLine[] = stacked
                      ? series
                          .filter((v) => datum.segments[v] !== undefined)
                          .map((v) => ({ label: dimensionValueLabel(dimension.key, v), value: full(datum.segments[v] ?? 0), color: dimensionValueColor(dimension, v) ?? undefined }))
                      : []
                    lines.push({ label: stacked ? 'Total' : metricLabel(metric), value: full(datum.total), color: stacked ? undefined : 'var(--highlight)' })
                    return <TooltipCard title={datum.label} lines={lines} />
                  }}
                />
                {stacked && dimension ? (
                  series.map((value) => (
                    <Bar
                      key={value}
                      dataKey={(d: Datum) => d.segments[value] ?? 0}
                      name={value}
                      stackId="segments"
                      fill={dimensionValueColor(dimension, value) ?? 'var(--highlight)'}
                      stroke="var(--card)"
                      strokeWidth={2}
                      maxBarSize={18}
                      {...chartMotion}
                    />
                  ))
                ) : (
                  <Bar dataKey="total" fill="var(--highlight)" radius={[0, 5, 5, 0]} maxBarSize={22} background={{ fill: 'var(--muted)', radius: 5 }} {...chartMotion}>
                    <LabelList dataKey="total" position="right" offset={12} formatter={(value) => full(Number(value))} className="figures fill-foreground text-[13px] font-semibold" />
                  </Bar>
                )}
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
        {hidden > 0 && <p className="text-xs text-muted-foreground">{hidden} more are listed in the table below.</p>}
    </Panel>
  )
}

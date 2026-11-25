import { Info } from 'lucide-react'
import { Line, LineChart, ResponsiveContainer } from 'recharts'

import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { Formatters } from '@/lib/format'
import { delay, useCountUp } from '@/lib/motion'
import { cn } from '@/lib/utils'
import { FAMILY_LABEL } from '@/lib/platforms'
import type { DatasetInfo, ReportResponse, TimePoint } from '@/types/report'

interface MetricGridProps {
  report: ReportResponse
  dataset: DatasetInfo
  fmt: Formatters
}

const REACH_HELP =
  'Reach counts unique people, so it cannot be added across rows. It is shown for the whole account or a single row.'
const UNITS_HELP =
  'These result types count different things (for example link clicks and landing page views), so they are not added together. The table lists each type.'

interface Figure {
  label: string
  /** Null shows a dash; numbers count up from their previous value. */
  value: number | null
  format: (value: number) => string
  foot: string
  help?: string
  trend?: (point: TimePoint) => number
}

/**
 * The headline figures as one band. The outcome the client pays for (cost per result) leads by size,
 * wide and set in brand blue; the four supporting figures follow, read left to right.
 */
export function MetricGrid({ report, dataset, fmt }: MetricGridProps) {
  const { summary } = report
  const primary = summary.families.find((f) => f.family === summary.primary_family)
  const others = summary.families.filter((f) => f !== primary && f.results !== null).slice(0, 2)
  const useLink = summary.link_clicks !== null
  const campaigns = new Set(report.rows.map((row) => row.campaign_name)).size
  const familyName = primary ? FAMILY_LABEL[primary.family] : null
  const types = primary?.result_types.join(', ')

  const costPerResult: Figure = {
    label: primary?.cost_basis === 'thousand' ? 'Cost per 1,000 reached' : `Cost per ${familyName?.singular ?? 'result'}`,
    value: primary?.cost_per_result ?? null,
    format: fmt.currency,
    foot: others.length
      ? `Also ${others.map((f) => `${fmt.integer(f.results ?? 0)} ${FAMILY_LABEL[f.family].plural.toLowerCase()}`).join(' · ')}`
      : primary?.results != null
        ? `${fmt.integer(Math.round(primary.results))} ${types || familyName?.plural.toLowerCase()} from ${fmt.currency(summary.amount_spent)} spent`
        : 'Spend ÷ results',
  }

  const supporting: Figure[] = [
    {
      label: 'Amount spent',
      value: summary.amount_spent,
      format: fmt.currency,
      foot: `Across ${fmt.integer(campaigns)} campaign${campaigns === 1 ? '' : 's'}${dataset.currency ? ` · ${dataset.currency}` : ''}`,
      trend: (p) => p.amount_spent,
    },
    {
      label: familyName ? familyName.plural : 'Results',
      value: primary?.results ?? null,
      format: (v) => fmt.integer(Math.round(v)),
      foot: !primary ? 'No result type in this selection' : types && types !== familyName?.plural ? types : 'Meta result',
      help: primary && primary.results === null ? UNITS_HELP : undefined,
    },
    {
      label: useLink ? 'Link clicks' : 'Clicks (all)',
      value: useLink ? summary.link_clicks : summary.clicks,
      format: (v) => fmt.integer(Math.round(v)),
      foot: useLink
        ? `CTR ${fmt.percent(summary.link_ctr ?? 0)} · CPC ${fmt.currency(summary.link_cpc ?? 0)}`
        : summary.clicks === null
          ? 'No click data in this export'
          : `CTR ${fmt.percent(summary.ctr)} · CPC ${fmt.currency(summary.cpc)}`,
      trend: (p) => (useLink ? (p.link_clicks ?? 0) : (p.clicks ?? 0)),
    },
    {
      label: 'Impressions',
      value: summary.impressions,
      format: (v) => fmt.integer(Math.round(v)),
      foot:
        summary.reach === null
          ? 'Reach not additive here'
          : `Reach ${fmt.integer(summary.reach)} · Frequency ${fmt.decimal(summary.frequency ?? 0)}`,
      help: summary.reach === null ? REACH_HELP : undefined,
      trend: (p) => p.impressions,
    },
  ]

  // With no result in the selection there is no cost per result to lead with: spend leads instead.
  const [lead, ...rest] = costPerResult.value === null ? [...supporting, costPerResult] : [costPerResult, ...supporting]
  const figures = [lead, ...rest]
  const showTrend = report.timeseries.length > 1

  return (
    <section aria-label="Key figures" className="motion-rise overflow-hidden rounded-xl bg-border">
      {/* Lead + 2 + 2 on small screens; on wide ones the lead takes two of six columns. */}
      <dl className="grid grid-cols-1 gap-px sm:grid-cols-2 xl:grid-cols-6">
        {figures.map((figure, index) => {
          const leading = index === 0
          return (
          <div
            key={figure.label}
            className={cn('motion-fade bg-card px-6 py-6', leading && 'sm:col-span-2 xl:py-7')}
            style={delay(120 + index * 70)}
          >
            <dt className="flex items-center gap-1.5 text-sm font-medium text-secondary-foreground">
              <span className="truncate" title={figure.label}>{figure.label}</span>
              {figure.help && (
                <Tooltip>
                  <TooltipTrigger aria-label={`About ${figure.label}`} className="rounded-sm text-input hover:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
                    <Info className="size-3.5" />
                  </TooltipTrigger>
                  <TooltipContent className="max-w-64">{figure.help}</TooltipContent>
                </Tooltip>
              )}
            </dt>
            {/* Brand blue at display size keeps 3:1, the large-text contrast minimum. */}
            <dd className={cn('mt-3 leading-none font-semibold tracking-[-0.035em] figures', leading ? 'text-[44px] text-highlight xl:text-[52px]' : 'text-[34px]')}>
              {figure.value === null ? '—' : <CountUp value={figure.value} format={figure.format} />}
            </dd>
            {showTrend && figure.trend && <Sparkline points={report.timeseries} value={figure.trend} />}
            <dd className="mt-3 truncate text-[13px] text-muted-foreground" title={figure.foot}>{figure.foot}</dd>
          </div>
          )
        })}
      </dl>
    </section>
  )
}

function CountUp({ value, format }: { value: number; format: (value: number) => string }) {
  const shown = useCountUp(value)
  // The final figure is always the exact one; only the frames in between are interpolated.
  return <>{format(shown === value ? value : shown)}</>
}

function Sparkline({ points, value }: { points: TimePoint[]; value: (p: TimePoint) => number }) {
  const data = points.map((p) => ({ v: value(p) }))
  return (
    <div className="mt-3 h-8" aria-hidden>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 2, right: 2, bottom: 2, left: 2 }}>
          <Line type="monotone" dataKey="v" stroke="var(--highlight)" strokeWidth={1.75} dot={false} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

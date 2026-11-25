import { Panel } from '@/components/dashboard/Panel'
import { delay } from '@/lib/motion'
import { formatPeriod, type Formatters } from '@/lib/format'
import { FAMILY_LABEL, costBasisSuffix, dimensionValueColor, dimensionValueLabel } from '@/lib/platforms'
import type { DatasetInfo, ReportResponse } from '@/types/report'

interface BreakdownListProps {
  report: ReportResponse
  dataset: DatasetInfo
  fmt: Formatters
}

/** The list beside the chart: the mix across breakdown values, or cost efficiency by campaign. */
export function BreakdownList({ report, dataset, fmt }: BreakdownListProps) {
  return report.query.breakdown.length > 0 ? <Mix report={report} dataset={dataset} fmt={fmt} /> : <Efficiency report={report} dataset={dataset} fmt={fmt} />
}

function Meter({ fraction, color }: { fraction: number; color: string }) {
  return (
    <div className="h-1 overflow-hidden rounded-full bg-secondary" aria-hidden>
      <div className="motion-grow-x h-full rounded-full" style={{ width: `${Math.max(2, fraction * 100)}%`, backgroundColor: color, ...delay(420) }} />
    </div>
  )
}

function Mix({ report, dataset, fmt }: BreakdownListProps) {
  const key = report.query.breakdown[0] ?? ''
  const dimension = dataset.dimensions.find((d) => d.key === key)
  const totals = report.breakdown_totals
  const spend = totals.reduce((sum, t) => sum + t.metrics.amount_spent, 0)

  return (
    <Panel className="h-full" enterDelay={320} title={`Mix by ${dimension?.label.toLowerCase() ?? key}`} description="Share of spend across the selected rows">
        <ul className="max-h-[28rem] space-y-5 overflow-y-auto pr-1">
          {totals.map(({ values, label, metrics }) => {
            const value = values[key] ?? label
            const color = dimensionValueColor(dimension, value) ?? 'var(--highlight)'
            const share = spend > 0 ? metrics.amount_spent / spend : 0
            const family = metrics.families[0]
            return (
              <li key={label} className="space-y-1.5">
                <div className="flex items-baseline gap-2 text-[15px]">
                  <span aria-hidden className="size-2.5 shrink-0 self-center rounded-[3px]" style={{ backgroundColor: color }} />
                  <span className="min-w-0 truncate font-medium" title={value}>{dimensionValueLabel(key, value)}</span>
                  <span className="ml-auto shrink-0 tabular-nums">{fmt.currency(metrics.amount_spent)}</span>
                  <span className="w-14 shrink-0 text-right text-xs text-muted-foreground tabular-nums">{fmt.decimal(share * 100)}%</span>
                </div>
                <Meter fraction={share} color={color} />
                <div className="flex flex-wrap gap-x-3 text-[13px] text-muted-foreground tabular-nums">
                  <span>CTR {metrics.clicks === null ? '—' : fmt.percent(metrics.ctr)}</span>
                  <span>
                    {family?.results != null
                      ? `${fmt.integer(family.results)} ${family.results === 1 ? FAMILY_LABEL[family.family].singular : FAMILY_LABEL[family.family].plural.toLowerCase()}${
                          family.cost_per_result != null ? ` · ${fmt.currency(family.cost_per_result)}${costBasisSuffix(family.cost_basis)} each` : ''
                        }`
                      : 'No results'}
                  </span>
                </div>
              </li>
            )
          })}
        </ul>
        {totals.length === 0 && <p className="text-sm text-muted-foreground">No rows in this selection.</p>}
    </Panel>
  )
}

function Efficiency({ report, fmt }: BreakdownListProps) {
  const primary = report.summary.primary_family
  const converting = report.rows
    .filter((row) => row.result_family === primary && row.results !== null && row.results > 0 && row.cost_per_result !== null)
    .sort((a, b) => (a.cost_per_result ?? 0) - (b.cost_per_result ?? 0))
  const others = report.rows.length - converting.length
  const worst = converting.reduce((max, row) => Math.max(max, row.cost_per_result ?? 0), 0)
  const multiPeriod = report.timeseries.length > 1
  const noun = primary ? FAMILY_LABEL[primary].singular : 'result'

  return (
    <Panel
      className="h-full"
      enterDelay={320}
      title={`Cost per ${noun}`}
      description={`Lowest first${primary ? `, ${FAMILY_LABEL[primary].plural.toLowerCase()} only` : ''}${multiPeriod ? ', by campaign and period' : ', by campaign'}`}
    >
        <ol className="max-h-[28rem] space-y-5 overflow-y-auto pr-1">
          {converting.map((row) => (
            <li key={`${row.campaign_name}|${row.reporting_start}|${row.reporting_end}`} className="space-y-1.5">
              <div className="flex items-baseline gap-2 text-[15px]">
                <span className="min-w-0 truncate font-medium" title={row.campaign_name}>{row.campaign_name}</span>
                <span className="ml-auto shrink-0 tabular-nums">
                  {fmt.currency(row.cost_per_result ?? 0)}
                  {costBasisSuffix(row.cost_basis)}
                </span>
              </div>
              <Meter fraction={worst > 0 ? (row.cost_per_result ?? 0) / worst : 0} color="var(--highlight)" />
              <div className="text-[13px] text-muted-foreground tabular-nums">
                {multiPeriod && `${formatPeriod(row.reporting_start, row.reporting_end)} · `}
                {fmt.integer(row.results ?? 0)} {row.result_type} · {fmt.currency(row.amount_spent)} spent
              </div>
            </li>
          ))}
        </ol>
        {converting.length === 0 && <p className="text-sm text-muted-foreground">No rows recorded results in this selection.</p>}
        {others > 0 && (
          <p className="mt-4 text-xs text-muted-foreground">
            {others} other {others === 1 ? 'row' : 'rows'} recorded no {primary ? FAMILY_LABEL[primary].plural.toLowerCase() : 'results'}; see the table.
          </p>
        )}
    </Panel>
  )
}

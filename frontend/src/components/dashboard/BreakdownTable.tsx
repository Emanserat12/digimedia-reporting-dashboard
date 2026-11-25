import { useState } from 'react'
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight } from 'lucide-react'

import { Panel } from '@/components/dashboard/Panel'
import { Button } from '@/components/ui/button'
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { formatPeriod, type Formatters } from '@/lib/format'
import { FAMILY_LABEL, costBasisSuffix, dimensionValueColor, dimensionValueLabel, rowDimensionValue } from '@/lib/platforms'
import { cn } from '@/lib/utils'
import type { DatasetInfo, Metrics, MetricInfo, ReportResponse, SortKey, SortOrder, UnifiedCampaignRow } from '@/types/report'

interface BreakdownTableProps {
  report: ReportResponse
  dataset: DatasetInfo
  fmt: Formatters
  onSort: (sort: SortKey, order: SortOrder) => void
}

const PAGE_SIZES = [25, 50, 100] as const
type PageSize = (typeof PAGE_SIZES)[number]

interface Column {
  id: string
  label: string
  sort?: SortKey
  cell: (row: UnifiedCampaignRow) => string
  total: (summary: Metrics) => string
}

const dash = '—'

function buildColumns(dataset: DatasetInfo, summary: Metrics, fmt: Formatters): Column[] {
  const primary = summary.families.find((f) => f.family === summary.primary_family)
  const singleFamily = summary.families.length === 1 && primary
  const columns: Column[] = [
    { id: 'spend', label: 'Spend', sort: 'amount_spent', cell: (r) => fmt.currency(r.amount_spent), total: (s) => fmt.currency(s.amount_spent) },
    { id: 'impressions', label: 'Impressions', sort: 'impressions', cell: (r) => fmt.integer(r.impressions), total: (s) => fmt.integer(s.impressions) },
    { id: 'reach', label: 'Reach', sort: 'reach', cell: (r) => (r.reach === null ? dash : fmt.integer(r.reach)), total: (s) => (s.reach === null ? dash : fmt.integer(s.reach)) },
    { id: 'frequency', label: 'Frequency', sort: 'frequency', cell: (r) => (r.frequency === null ? dash : fmt.decimal(r.frequency)), total: (s) => (s.frequency === null ? dash : fmt.decimal(s.frequency)) },
    {
      id: 'results',
      label: 'Results',
      sort: 'results',
      cell: (r) => (r.result_family === 'none' || r.results === null ? dash : fmt.integer(r.results)),
      total: () => (singleFamily && singleFamily.results !== null ? fmt.integer(singleFamily.results) : dash),
    },
    {
      id: 'cost_per_result',
      label: 'Cost / result',
      sort: 'cost_per_result',
      cell: (r) => (r.result_family === 'none' || r.cost_per_result === null ? dash : `${fmt.currency(r.cost_per_result)}${costBasisSuffix(r.cost_basis)}`),
      total: () =>
        singleFamily && singleFamily.cost_per_result !== null ? `${fmt.currency(singleFamily.cost_per_result)}${costBasisSuffix(singleFamily.cost_basis)}` : dash,
    },
    { id: 'ctr', label: 'CTR (all)', sort: 'ctr', cell: (r) => fmt.percent(r.ctr), total: (s) => (s.clicks === null ? dash : fmt.percent(s.ctr)) },
    { id: 'cpc', label: 'CPC (all)', sort: 'cpc', cell: (r) => fmt.currency(r.cpc), total: (s) => (s.clicks === null ? dash : fmt.currency(s.cpc)) },
  ]
  if (dataset.has_link_clicks) {
    columns.push(
      { id: 'link_clicks', label: 'Link clicks', sort: 'link_clicks', cell: (r) => (r.link_clicks === null ? dash : fmt.integer(r.link_clicks)), total: (s) => (s.link_clicks === null ? dash : fmt.integer(s.link_clicks)) },
      { id: 'link_ctr', label: 'CTR (link)', sort: 'link_ctr', cell: (r) => (r.link_ctr === null ? dash : fmt.percent(r.link_ctr)), total: (s) => (s.link_ctr === null ? dash : fmt.percent(s.link_ctr)) },
    )
  }
  for (const metric of dataset.extra_metrics) {
    columns.push({
      id: `x_${metric.key}`,
      label: metric.label,
      cell: (r) => formatExtra(metric, r.extra_metrics[metric.key], fmt),
      total: (s) => formatExtra(metric, s.extra_metrics[metric.key], fmt),
    })
  }
  return columns
}

function formatExtra(metric: MetricInfo, value: number | undefined, fmt: Formatters): string {
  if (value === undefined) return dash
  if (metric.kind === 'currency') return fmt.currency(value)
  if (metric.kind === 'ratio') return `${fmt.decimal(value)}×`
  return fmt.integer(value)
}

export function BreakdownTable({ report, dataset, fmt, onSort }: BreakdownTableProps) {
  const { sort, order } = report.query
  const breakdown = report.query.breakdown[0] ?? null
  const dimension = dataset.dimensions.find((d) => d.key === breakdown)
  const multiPeriod = report.timeseries.length > 1
  const labelColumns = 1 + (dimension ? 1 : 0) + (multiPeriod ? 1 : 0)
  const columns = buildColumns(dataset, report.summary, fmt)
  const rolledUp = report.rows.some((row) => row.aggregated)
  const families = report.summary.families.map((f) => FAMILY_LABEL[f.family].plural.toLowerCase())
  const head = 'h-11 bg-subtle text-[13px] font-medium text-muted-foreground'

  const toggle = (key: SortKey) => onSort(key, sort === key && order === 'desc' ? 'asc' : 'desc')

  // Paging is a view of the rows the API already sorted. Any change of query starts again at
  // page one (derived from the query, so no effect is needed to reset it).
  const resetKey = `${JSON.stringify(report.query)}|${report.rows.length}`
  const [paging, setPaging] = useState<{ key: string; page: number; size: PageSize }>({ key: resetKey, page: 0, size: PAGE_SIZES[0] })
  const size = paging.size
  const pages = Math.max(1, Math.ceil(report.rows.length / size))
  const page = paging.key === resetKey ? Math.min(paging.page, pages - 1) : 0
  const visible = report.rows.slice(page * size, page * size + size)
  const goTo = (next: number) => setPaging({ key: resetKey, page: next, size })

  return (
    <Panel
      bodyClassName="p-0"
      enterDelay={400}
      title={dimension ? `Campaigns by ${dimension.label.toLowerCase()}` : 'All campaigns'}
      description={[
        `${report.rows.length} row${report.rows.length === 1 ? '' : 's'}`,
        families.length > 1 ? `results include ${families.join(', ')}` : null,
        rolledUp ? 'rows marked * are added up from finer rows, so their reach is not shown' : null,
      ]
        .filter(Boolean)
        .join(' · ')}
    >
        <Table className="text-sm">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead className={cn(head, 'pl-6')}>Campaign</TableHead>
              {dimension && <TableHead className={head}>{dimension.label}</TableHead>}
              {multiPeriod && <TableHead className={head}>Period</TableHead>}
              {columns.map((column) => {
                if (!column.sort) {
                  return <TableHead key={column.id} className={cn(head, 'text-right')}>{column.label}</TableHead>
                }
                const key = column.sort
                const active = sort === key
                const Icon = active ? (order === 'asc' ? ArrowUp : ArrowDown) : ArrowUpDown
                return (
                  <TableHead key={column.id} className={cn(head, 'text-right')} aria-sort={active ? (order === 'asc' ? 'ascending' : 'descending') : 'none'}>
                    <button
                      type="button"
                      onClick={() => toggle(key)}
                      className={cn(
                        '-mx-1.5 inline-flex items-center gap-1 rounded-md px-1.5 py-1 transition-colors duration-150',
                        'hover:bg-secondary hover:text-foreground active:bg-input/60',
                        'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
                        active ? 'text-foreground' : 'text-muted-foreground',
                      )}
                    >
                      {column.label}
                      <Icon className={cn('size-3', !active && 'opacity-40')} aria-hidden />
                    </button>
                  </TableHead>
                )
              })}
            </TableRow>
          </TableHeader>
          <TableBody>
            {visible.map((row, index) => {
              const value = breakdown ? rowDimensionValue(row, breakdown) : null
              const color = value !== null ? dimensionValueColor(dimension, value) : null
              return (
                <TableRow key={`${row.campaign_name}|${value ?? ''}|${row.reporting_start}|${index}`} className="hover:bg-subtle">
                  <TableCell className="max-w-[22rem] py-3.5 pl-6" title={row.campaign_name}>
                    <div className="truncate text-[15px] font-medium text-foreground">
                      {row.campaign_name}
                      {row.aggregated && <span className="text-muted-foreground" title="Added up from finer rows"> *</span>}
                    </div>
                    <div className="mt-0.5 truncate text-[13px] text-muted-foreground">
                      {[row.objective, row.result_family === 'none' ? 'No single result type' : row.result_type].filter(Boolean).join(' · ')}
                    </div>
                  </TableCell>
                  {dimension && value !== null && (
                    <TableCell className="max-w-[14rem] truncate" title={value}>
                      <span className="inline-flex items-center gap-1.5">
                        {color && <span aria-hidden className="size-2 shrink-0 rounded-full" style={{ backgroundColor: color }} />}
                        {dimensionValueLabel(dimension.key, value)}
                      </span>
                    </TableCell>
                  )}
                  {multiPeriod && (
                    <TableCell className="whitespace-nowrap tabular-nums">{formatPeriod(row.reporting_start, row.reporting_end)}</TableCell>
                  )}
                  {columns.map((column) => (
                    <TableCell
                      key={column.id}
                      className={cn('pr-4 text-right figures text-secondary-foreground', column.sort && sort === column.sort && 'font-semibold text-foreground')}
                    >
                      {column.cell(row)}
                    </TableCell>
                  ))}
                </TableRow>
              )
            })}
          </TableBody>
          {report.rows.length > 1 && (
            <TableFooter className="bg-subtle">
              <TableRow className="hover:bg-transparent">
                <TableCell className="py-3.5 pl-6 text-[15px] font-semibold" colSpan={labelColumns}>
                  Total
                  {pages > 1 && <span className="ml-2 text-[13px] font-normal text-muted-foreground">all {fmt.integer(report.rows.length)} rows</span>}
                </TableCell>
                {columns.map((column) => (
                  <TableCell key={column.id} className="text-right font-semibold figures">
                    {column.total(report.summary)}
                  </TableCell>
                ))}
              </TableRow>
            </TableFooter>
          )}
        </Table>
        {report.rows.length > PAGE_SIZES[0] && (
          <Pagination
            page={page}
            pages={pages}
            size={size}
            total={report.rows.length}
            onPage={goTo}
            onSize={(next) => setPaging({ key: resetKey, page: 0, size: next })}
            fmt={fmt}
          />
        )}
    </Panel>
  )
}

interface PaginationProps {
  page: number
  pages: number
  size: PageSize
  total: number
  onPage: (page: number) => void
  onSize: (size: PageSize) => void
  fmt: Formatters
}

/** Page numbers with the first, last and neighbours of the current page; gaps shown as an ellipsis. */
function pageList(page: number, pages: number): (number | 'gap')[] {
  const wanted = new Set([0, pages - 1, page - 1, page, page + 1].filter((p) => p >= 0 && p < pages))
  const sorted = [...wanted].sort((a, b) => a - b)
  return sorted.flatMap((p, index) => (index > 0 && p - (sorted[index - 1] ?? p) > 1 ? ['gap' as const, p] : [p]))
}

function Pagination({ page, pages, size, total, onPage, onSize, fmt }: PaginationProps) {
  const from = page * size + 1
  const to = Math.min(total, (page + 1) * size)
  return (
    <nav aria-label="Table pages" className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 border-t px-6 py-4 text-sm">
      <div className="flex items-center gap-4 text-muted-foreground">
        <span className="figures">
          Showing <span className="font-medium text-foreground">{fmt.integer(from)}–{fmt.integer(to)}</span> of {fmt.integer(total)} rows
        </span>
        <label className="flex items-center gap-2">
          <span>Rows per page</span>
          <select
            value={size}
            onChange={(event) => onSize(Number(event.target.value) as PageSize)}
            className="h-8 rounded-md border bg-card px-2 text-sm text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            {PAGE_SIZES.map((option) => (
              <option key={option} value={option}>{option}</option>
            ))}
          </select>
        </label>
      </div>

      <div className="flex items-center gap-1">
        <Button variant="ghost" size="icon" aria-label="Previous page" disabled={page === 0} onClick={() => onPage(page - 1)}>
          <ChevronLeft />
        </Button>
        {pageList(page, pages).map((item, index) =>
          item === 'gap' ? (
            <span key={`gap-${index}`} className="px-1.5 text-muted-foreground" aria-hidden>…</span>
          ) : (
            <button
              key={item}
              type="button"
              aria-current={item === page ? 'page' : undefined}
              onClick={() => onPage(item)}
              className={cn(
                'inline-flex size-8 items-center justify-center rounded-md figures transition-colors duration-150',
                'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
                item === page ? 'bg-primary font-medium text-primary-foreground' : 'text-secondary-foreground hover:bg-secondary hover:text-foreground',
              )}
            >
              {item + 1}
            </button>
          ),
        )}
        <Button variant="ghost" size="icon" aria-label="Next page" disabled={page >= pages - 1} onClick={() => onPage(page + 1)}>
          <ChevronRight />
        </Button>
      </div>
    </nav>
  )
}

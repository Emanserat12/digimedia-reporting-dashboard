import { useEffect, useState, type CSSProperties } from 'react'
import { ArrowDown, Check, FileSpreadsheet } from 'lucide-react'

import { useCountUp, useReducedMotion } from '@/lib/motion'
import { cn } from '@/lib/utils'

/**
 * The upload page's picture: a raw Ads Manager sheet is read row by row, then becomes the
 * report's figures. Sample rows only (labelled as an example); the totals are their real sums.
 */
const SAMPLE = [
  { campaign: 'Spring launch', platform: 'Instagram', impressions: 48210, spend: 1180.4, results: 52 },
  { campaign: 'Lookalike 1%', platform: 'Facebook', impressions: 36975, spend: 862.15, results: 37 },
  { campaign: 'Retargeting 30d', platform: 'Instagram', impressions: 29440, spend: 741.9, results: 41 },
  { campaign: 'Brand awareness', platform: 'Threads', impressions: 41320, spend: 518.25, results: 0 },
  { campaign: 'Booking push', platform: 'Facebook', impressions: 22105, spend: 409.3, results: 23 },
] as const

const TOTAL_SPEND = SAMPLE.reduce((sum, row) => sum + row.spend, 0)
const TOTAL_IMPRESSIONS = SAMPLE.reduce((sum, row) => sum + row.impressions, 0)
const TOTAL_RESULTS = SAMPLE.reduce((sum, row) => sum + row.results, 0)
const MAX_SPEND = Math.max(...SAMPLE.map((row) => row.spend))

const ROW_HEIGHT = 36
const money = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 })
const integer = new Intl.NumberFormat('en-US')

type Phase = 'sheet' | 'scan' | 'report'

/** One loop: rows appear, a reader passes over each, the report builds, holds, and starts again. */
function useStoryboard(reduced: boolean): { phase: Phase; scanned: number; cycle: number } {
  const [state, setState] = useState({ phase: 'sheet' as Phase, scanned: 0, cycle: 0 })

  useEffect(() => {
    if (reduced) return
    const timers: number[] = []
    const at = (ms: number, next: () => void) => timers.push(window.setTimeout(next, ms))
    const run = (cycle: number) => {
      setState({ phase: 'sheet', scanned: 0, cycle })
      SAMPLE.forEach((_, index) => at(900 + index * 340, () => setState({ phase: 'scan', scanned: index + 1, cycle })))
      at(900 + SAMPLE.length * 340 + 300, () => setState({ phase: 'report', scanned: SAMPLE.length, cycle }))
      at(9200, () => run(cycle + 1))
    }
    run(0)
    return () => timers.forEach((timer) => window.clearTimeout(timer))
  }, [reduced])

  // Reduced motion: the finished report, still.
  return reduced ? { phase: 'report', scanned: SAMPLE.length, cycle: 0 } : state
}

export function ExportToReport() {
  const reduced = useReducedMotion()
  const { phase, scanned, cycle } = useStoryboard(reduced)
  const built = phase === 'report'

  return (
    <figure data-ui aria-label="Example: a Meta Ads export becoming a report" className="rounded-2xl bg-card p-5 sm:p-6">
      <figcaption className="mb-4 flex items-center justify-between gap-3 text-[13px] text-muted-foreground">
        <span className="flex items-center gap-2 text-foreground">
          <FileSpreadsheet className="size-4 opacity-70" aria-hidden />
          <span className="font-medium">campaigns_export.xlsx</span>
        </span>
        <span>Example</span>
      </figcaption>

      {/* The raw sheet, as Ads Manager exports it. */}
      <div className="relative overflow-hidden rounded-lg border bg-background/40">
        <div className="grid grid-cols-[1.6fr_1fr_1fr_0.9fr] border-b px-3 text-[12px] font-medium text-muted-foreground" style={{ height: ROW_HEIGHT, alignItems: 'center' }}>
          <span>Campaign name</span>
          <span>Platform</span>
          <span className="text-right">Impressions</span>
          <span className="text-right">Amount spent</span>
        </div>
        <div className="relative">
          {!reduced && phase === 'scan' && (
            <div
              aria-hidden
              className="absolute inset-x-0 border-y border-ring/50 bg-ring/10 transition-transform duration-300 ease-out"
              style={{ height: ROW_HEIGHT, transform: `translateY(${(scanned - 1) * ROW_HEIGHT}px)` }}
            />
          )}
          {SAMPLE.map((row, index) => (
            <div
              key={`${cycle}-${row.campaign}`}
              className="motion-rise relative grid grid-cols-[1.6fr_1fr_1fr_0.9fr] items-center px-3 text-[13px] text-secondary-foreground"
              style={{ height: ROW_HEIGHT, '--delay': `${index * 90}ms` } as CSSProperties}
            >
              <span className="flex min-w-0 items-center gap-2 text-foreground">
                <Check className={cn('size-3.5 shrink-0 text-status-good transition-opacity duration-300', index < scanned ? 'opacity-100' : 'opacity-0')} aria-hidden />
                <span className="truncate">{row.campaign}</span>
              </span>
              <span>{row.platform}</span>
              <span className="text-right figures">{integer.format(row.impressions)}</span>
              <span className="text-right figures">{money.format(row.spend)}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="flex items-center gap-3 py-4 text-[13px] text-muted-foreground" aria-live="polite">
        <span className={cn('flex size-7 items-center justify-center rounded-full border transition-colors duration-300', built && 'border-status-good text-status-good')}>
          {built ? <Check className="size-3.5" aria-hidden /> : <ArrowDown className="size-3.5" aria-hidden />}
        </span>
        <span>
          {phase === 'sheet' && 'Reading the export'}
          {phase === 'scan' && `Checking row ${scanned} of ${SAMPLE.length} · matching platforms and result types`}
          {phase === 'report' && 'Report ready · totals reconciled with the sheet'}
        </span>
      </div>

      {/* The report it becomes; remounted each loop so its figures always count up from zero. */}
      <ReportPreview key={cycle} built={built} reduced={reduced} />
    </figure>
  )
}

function ReportPreview({ built, reduced }: { built: boolean; reduced: boolean }) {
  const spend = useCountUp(built ? TOTAL_SPEND : 0, 900)
  const impressions = useCountUp(built ? TOTAL_IMPRESSIONS : 0, 900)
  const results = useCountUp(built ? TOTAL_RESULTS : 0, 900)

  return (
      <div className={cn('rounded-lg bg-white p-4 text-[#252a31] transition-opacity duration-500', built ? 'opacity-100' : 'opacity-35')}>
        <dl className="grid grid-cols-3 gap-4 border-b border-[#ebedef] pb-4">
          {[
            { label: 'Amount spent', value: money.format(spend) },
            { label: 'Impressions', value: integer.format(Math.round(impressions)) },
            { label: 'Purchases', value: integer.format(Math.round(results)) },
          ].map((figure) => (
            <div key={figure.label} className="min-w-0">
              <dt className="truncate text-[12px] text-[#5f6872]">{figure.label}</dt>
              <dd className="mt-1 text-xl font-semibold tracking-[-0.03em] figures sm:text-2xl">{figure.value}</dd>
            </div>
          ))}
        </dl>
        <ul className="space-y-2.5 pt-4" aria-label="Spend by campaign">
          {[...SAMPLE].sort((a, b) => b.spend - a.spend).map((row, index) => (
            <li key={row.campaign} className="grid grid-cols-[7.5rem_1fr_3.5rem] items-center gap-3 text-[12px]">
              <span className="truncate text-[#3a4049]">{row.campaign}</span>
              <span className="h-2 overflow-hidden rounded-full bg-[#f4f5f6]">
                <span
                  className={cn('block h-full rounded-full bg-[#1496e8]', built && !reduced && 'motion-grow-x')}
                  style={{ width: `${(row.spend / MAX_SPEND) * 100}%`, '--delay': `${index * 80}ms`, transform: built || reduced ? undefined : 'scaleX(0)' } as CSSProperties}
                />
              </span>
              <span className="text-right text-[#5f6872] figures">{money.format(row.spend)}</span>
            </li>
          ))}
        </ul>
      </div>
  )
}

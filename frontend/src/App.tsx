import { useCallback, useEffect, useMemo, useState } from 'react'
import { CircleAlert, SearchX } from 'lucide-react'

import { BreakdownList } from '@/components/dashboard/BreakdownList'
import { BreakdownTable } from '@/components/dashboard/BreakdownTable'
import { AppBar, PageHeader, type Account, type SyncState } from '@/components/dashboard/DashboardHeader'
import { DashboardSkeleton } from '@/components/dashboard/DashboardSkeleton'
import { ErrorBoundary } from '@/components/dashboard/ErrorBoundary'
import { FilterBar } from '@/components/dashboard/FilterBar'
import { MastheadField } from '@/components/dashboard/MastheadField'
import { MetricGrid } from '@/components/dashboard/MetricGrid'
import { PerformanceChart } from '@/components/dashboard/PerformanceChart'
import { ReportFooter } from '@/components/dashboard/ReportFooter'
import { UploadPanel } from '@/components/dashboard/UploadPanel'
import { Button } from '@/components/ui/button'
import { useDashboardState } from '@/hooks/useDashboardState'
import { useReportData } from '@/hooks/useReportData'
import { createFormatters, formatPeriod } from '@/lib/format'
import { cn } from '@/lib/utils'
import { saveBlob } from '@/lib/download'
import { ApiError, DEV_BUILD, OUTDATED_API, downloadReportPdf } from '@/services/api'
import type { DatasetInfo, UploadResponse } from '@/types/report'

const FILE_NAME_KEY = 'dashboard:file-names'

/** Per-tab convenience only: remembers which file a dataset id came from. */
function rememberFileName(datasetId: string, name: string) {
  try {
    const names = JSON.parse(sessionStorage.getItem(FILE_NAME_KEY) ?? '{}') as Record<string, string>
    sessionStorage.setItem(FILE_NAME_KEY, JSON.stringify({ ...names, [datasetId]: name }))
  } catch {
    // Storage unavailable (private mode, blocked): the header falls back to a generic label.
  }
}

function recallFileName(datasetId: string | null): string | null {
  if (!datasetId) return null
  try {
    const names = JSON.parse(sessionStorage.getItem(FILE_NAME_KEY) ?? '{}') as Record<string, string>
    return names[datasetId] ?? null
  } catch {
    return null
  }
}

function App({ account = null }: { account?: Account | null }) {
  const { state, query, update, resetFilters, hasFilters, emptyFilters } = useDashboardState()
  const { dataset, report, error, isFetching, seed } = useReportData(state.datasetId, query)
  const [notice, setNotice] = useState<string | null>(null)
  const [downloading, setDownloading] = useState(false)
  const [downloadError, setDownloadError] = useState<string | null>(null)

  useEffect(() => {
    if (error?.status === 410) {
      setNotice('That report expired after 15 minutes without use, or the API restarted. Upload the export again to continue.')
      update({ datasetId: null, ...emptyFilters }, { replace: true })
    }
  }, [error, update, emptyFilters])

  const fmt = useMemo(() => createFormatters(dataset?.currency ?? null), [dataset?.currency])

  const onUploaded = useCallback(
    (response: UploadResponse, fileName: string) => {
      rememberFileName(response.dataset.dataset_id, fileName)
      // Seed under the query the server answered (the default view), so a different view in
      // the URL is fetched rather than mistaken for this one.
      seed(response, response.report.query)
      setNotice(null)
      update({ datasetId: response.dataset.dataset_id })
    },
    [seed, update],
  )

  // One PDF at a time; always the full account, whatever filters are on screen.
  const downloadPdf = useCallback(async () => {
    if (!state.datasetId || downloading) return
    setDownloading(true)
    setDownloadError(null)
    try {
      const { blob, fileName } = await downloadReportPdf(state.datasetId)
      saveBlob(blob, fileName)
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 410) return // the expiry notice is handled with the report itself
      setDownloadError(caught instanceof ApiError ? caught.message : 'The PDF could not be downloaded. Try again.')
    } finally {
      setDownloading(false)
    }
  }, [state.datasetId, downloading])

  const goToUpload = useCallback(() => update({ datasetId: null, ...emptyFilters }), [update, emptyFilters])
  const sync: SyncState = !state.datasetId ? 'idle' : error ? 'error' : isFetching || !report ? 'syncing' : 'synced'

  const frame = 'mx-auto max-w-[1600px] px-4 sm:px-8'

  return (
    <div className="min-h-screen">
      <AppBar dataset={dataset} sync={sync} busy={isFetching && Boolean(report)} account={account} onNewUpload={goToUpload} onDownload={report && dataset?.export_enabled === true ? downloadPdf : undefined} downloading={downloading} />

      <ErrorBoundary onReset={goToUpload}>
        {!state.datasetId ? (
          // The upload screen is one field of ink: nothing on it competes with the drop target.
          <div className="dark relative min-h-[calc(100vh-4rem)] overflow-hidden bg-masthead text-foreground">
            <MastheadField frequency={null} />
            <div className={cn(frame, 'relative')}>
              <UploadPanel notice={notice} onUploaded={onUploaded} />
            </div>
          </div>
        ) : !dataset || !report ? (
          error && error.status !== 410 ? (
            <main className={cn(frame, 'py-12')}>
              <LoadError message={error.message} outdated={error.status === OUTDATED_API} onReset={goToUpload} />
            </main>
          ) : (
            <DashboardSkeleton frame={frame} />
          )
        ) : (
          <>
            {/* Masthead: the report's identity and every control that changes it. The KPI band
                below overlaps its lower edge, so the eye lands on the figures first. */}
            <div className="dark relative overflow-hidden bg-masthead text-foreground">
              <MastheadField frequency={report.summary.frequency} />
              <div className={cn(frame, 'relative space-y-8 pt-10 pb-28')}>
                <PageHeader
                  dataset={dataset}
                  fileName={recallFileName(state.datasetId)}
                  since={state.since}
                  until={state.until}
                  daily={report.granularity === 'daily'}
                  onDateChange={(range) => update(range)}
                />
                <FilterBar dataset={dataset} state={state} hasFilters={hasFilters} onChange={(patch) => update(patch)} onReset={resetFilters} />
              </div>
            </div>

            {/* relative: the band must paint above the positioned masthead it overlaps, also when
                reduced motion removes the entrance transform that used to lift it. */}
            <main className={cn(frame, 'relative -mt-20 space-y-6 pb-20')}>
              {error && error.status !== 410 && <InlineError message={error.message} onReset={resetFilters} />}
              {downloadError && <InlineError message={downloadError} action="Dismiss" onReset={() => setDownloadError(null)} />}

              {/* Content stays fully opaque while a view loads (a fade let the ink masthead show
                  through the overlapping band); progress is the line under the app bar. */}
              <div className="space-y-6" aria-busy={isFetching}>
                {report.rows.length === 0 ? (
                  <EmptySelection dataset={dataset} onReset={resetFilters} />
                ) : (
                  <>
                    <MetricGrid report={report} dataset={dataset} fmt={fmt} />
                    <div className="grid gap-6 lg:grid-cols-5">
                      <div className="min-w-0 lg:col-span-3">
                        <PerformanceChart report={report} dataset={dataset} fmt={fmt} />
                      </div>
                      <div className="min-w-0 lg:col-span-2">
                        <BreakdownList report={report} dataset={dataset} fmt={fmt} />
                      </div>
                    </div>
                    <BreakdownTable report={report} dataset={dataset} fmt={fmt} onSort={(sort, order) => update({ sort, order })} />
                  </>
                )}
              </div>
            </main>
            <ReportFooter dataset={dataset} />
          </>
        )}
      </ErrorBoundary>
    </div>
  )
}

function InlineError({ message, onReset, action = 'Reset filters' }: { message: string; onReset: () => void; action?: string }) {
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border border-destructive/25 bg-card px-4 py-3 text-sm" role="alert">
      <CircleAlert className="size-4 shrink-0 text-destructive" aria-hidden />
      <span className="min-w-0 flex-1 text-secondary-foreground">{message}</span>
      <Button size="sm" variant="outline" onClick={onReset}>{action}</Button>
    </div>
  )
}

function EmptySelection({ dataset, onReset }: { dataset: DatasetInfo; onReset: () => void }) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-lg border bg-card px-6 py-16 text-center">
      <SearchX className="size-6 text-muted-foreground" aria-hidden />
      <div className="space-y-1">
        <p className="font-medium">No rows match this selection</p>
        <p className="max-w-md text-sm text-muted-foreground text-pretty">
          The export covers {formatPeriod(dataset.reporting_start, dataset.reporting_end)}. A date range includes a row only when
          its whole reporting period falls inside it — totals for a longer period are never split.
        </p>
      </div>
      <Button size="sm" variant="outline" onClick={onReset}>Reset filters</Button>
    </div>
  )
}

function LoadError({ message, outdated, onReset }: { message: string; outdated: boolean; onReset: () => void }) {
  return (
    <div className="mx-auto max-w-xl space-y-4 rounded-lg border bg-card p-6" role="alert">
      <div className="flex gap-3">
        <CircleAlert className="mt-0.5 size-5 shrink-0 text-destructive" aria-hidden />
        <div className="space-y-1">
          <h1 className="text-base font-semibold">
            {outdated ? (DEV_BUILD ? 'The reporting API needs a restart' : 'This page needs a refresh') : 'The report could not be loaded'}
          </h1>
          <p className="text-sm text-secondary-foreground text-pretty">{message}</p>
        </div>
      </div>
      {outdated && DEV_BUILD && (
        <code className="block overflow-x-auto rounded bg-secondary px-3 py-2 font-mono text-xs">
          backend\.venv\Scripts\python -m uvicorn app.main:app --port 8000 --reload
        </code>
      )}
      <div className="flex gap-2">
        <Button size="sm" onClick={() => window.location.reload()}>Try again</Button>
        <Button size="sm" variant="outline" onClick={onReset}>Upload a file</Button>
      </div>
    </div>
  )
}

export default App

import { useRef, useState, type DragEvent } from 'react'
import { Check, ChevronDown, CircleAlert, FileSpreadsheet, LoaderCircle, RotateCcw, Upload } from 'lucide-react'

import { ExportToReport } from '@/components/dashboard/ExportToReport'
import { Button } from '@/components/ui/button'
import { delay } from '@/lib/motion'
import { cn } from '@/lib/utils'
import { ACCEPTED_EXTENSIONS, ApiError, DEV_BUILD, MAX_UPLOAD_BYTES, MAX_UPLOAD_MB, OUTDATED_API, uploadExport } from '@/services/api'
import type { UploadResponse } from '@/types/report'

interface UploadPanelProps {
  notice?: string | null
  onUploaded: (response: UploadResponse, fileName: string) => void
}

interface Guide {
  title: string
  detail: string
  steps: string[]
}

type Phase =
  | { kind: 'idle' }
  | { kind: 'uploading'; fileName: string; fraction: number }
  | { kind: 'processing'; fileName: string }
  | { kind: 'opening'; fileName: string }
  | { kind: 'error'; fileName: string | null; guide: Guide }

// Developer builds only: the live bundle never mentions local commands.
const API_COMMAND = DEV_BUILD ? 'backend\\.venv\\Scripts\\python -m uvicorn app.main:app --port 8000 --reload' : ''
const SUPPORT = 'DigiMediaGrow'
const REQUIRED_COLUMNS = 'Campaign name, Reach, Impressions, Amount spent, Reporting starts and Reporting ends'

/** Client-side checks give instant feedback; the API re-validates everything. */
function precheck(file: File): Guide | null {
  const name = file.name.toLowerCase()
  if (!ACCEPTED_EXTENSIONS.some((extension) => name.endsWith(extension))) {
    return {
      title: 'This file type is not supported',
      detail: `“${file.name}” is not an Excel or CSV file.`,
      steps: ['In Ads Manager, open the report and choose Export → Excel (.xlsx) or CSV.', 'Upload the downloaded file without renaming its extension.'],
    }
  }
  if (file.size === 0) {
    return { title: 'The file is empty', detail: `“${file.name}” has no content.`, steps: ['Export the report again from Ads Manager.'] }
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    return {
      title: `The file is larger than ${MAX_UPLOAD_MB} MB`,
      detail: `“${file.name}” is ${(file.size / 1024 / 1024).toFixed(1)} MB.`,
      steps: ['Export a shorter date range.', 'Remove breakdowns you do not need (for example Ad or Placement).'],
    }
  }
  return null
}

function guideFor(error: unknown): Guide {
  if (!(error instanceof ApiError)) {
    return { title: 'The upload failed', detail: 'Something unexpected went wrong.', steps: ['Try the upload again.'] }
  }
  switch (error.status) {
    case 0:
      return DEV_BUILD
        ? {
            title: 'The reporting API is not reachable',
            detail: 'The file never reached the server that reads it.',
            steps: ['Start the API from the project folder:', API_COMMAND, 'Then upload the file again.'],
          }
        : {
            title: 'The reporting service is not responding',
            detail: 'The file did not reach the server.',
            steps: ['Check your internet connection.', 'Try again in a minute.', `If it keeps failing, contact ${SUPPORT}.`],
          }
    case OUTDATED_API:
      return DEV_BUILD
        ? {
            title: 'The reporting API needs a restart',
            detail: 'It is still running code from before the last update, so its answers do not match this page.',
            steps: ['Stop the API (Ctrl+C in its terminal) and start it again:', API_COMMAND, 'Then upload the file again.'],
          }
        : { title: 'This page needs a refresh', detail: error.message, steps: ['Refresh the page, then upload the file again.'] }
    case 413:
      return {
        title: `The file is larger than ${MAX_UPLOAD_MB} MB`,
        detail: error.message,
        steps: ['Export a shorter date range.', 'Remove breakdowns you do not need (for example Ad or Placement).'],
      }
    case 400:
      return {
        title: 'This file cannot be read',
        detail: error.message,
        steps: ['Export the report from Ads Manager as Excel (.xlsx) or CSV.', 'Do not rename other file types (PDF, .xls) to .xlsx or .csv.'],
      }
    case 422:
      return {
        title: 'The export is missing something',
        detail: error.message,
        steps: [`The export must include ${REQUIRED_COLUMNS}.`, 'Use Ads Manager → Reports, add any missing columns, and export again.'],
      }
    case 429:
      return { title: 'Too many uploads in a minute', detail: error.message, steps: ['Wait a minute, then upload again.'] }
    default:
      return {
        title: 'The upload failed',
        detail: error.message,
        steps: [`Try the upload again. If it keeps failing, ${DEV_BUILD ? 'restart the API' : `contact ${SUPPORT}`}.`],
      }
  }
}

export function UploadPanel({ notice, onUploaded }: UploadPanelProps) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const [phase, setPhase] = useState<Phase>({ kind: 'idle' })
  const busy = phase.kind === 'uploading' || phase.kind === 'processing' || phase.kind === 'opening'

  async function submit(file: File) {
    const problem = precheck(file)
    if (problem) {
      setPhase({ kind: 'error', fileName: file.name, guide: problem })
      return
    }
    setPhase({ kind: 'uploading', fileName: file.name, fraction: 0 })
    try {
      const response = await uploadExport(file, (fraction) =>
        setPhase(fraction >= 1 ? { kind: 'processing', fileName: file.name } : { kind: 'uploading', fileName: file.name, fraction }),
      )
      setPhase({ kind: 'opening', fileName: file.name })
      onUploaded(response, file.name)
    } catch (error) {
      setPhase({ kind: 'error', fileName: file.name, guide: guideFor(error) })
    } finally {
      if (inputRef.current) inputRef.current.value = ''
    }
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    setDragging(false)
    const file = event.dataTransfer.files[0]
    if (file && !busy) void submit(file)
  }

  return (
    <div className="grid min-h-[calc(100vh-4rem)] gap-12 py-12 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.08fr)] lg:items-center lg:gap-16 xl:gap-24">
      <div className="max-w-xl space-y-8">
        <div className="motion-rise space-y-5">
          <h1 className="text-[40px] leading-[1.02] font-semibold tracking-[-0.04em] text-balance sm:text-[52px]">From raw export to client report</h1>
          <p className="text-lg leading-relaxed text-secondary-foreground text-pretty">
            Drop a Meta Ads Manager export and it becomes a clean, reconciled report in seconds. Files are read in
            memory, never stored, and discarded after 15 minutes without use.
          </p>
        </div>

        {notice && (
          <p className="motion-rise flex gap-2 rounded-md border border-status-warning/30 bg-status-warning/5 px-3 py-2.5 text-sm text-secondary-foreground" style={delay(60)}>
            <CircleAlert className="mt-0.5 size-4 shrink-0 text-status-warning" aria-hidden />
            {notice}
          </p>
        )}

        {/* The drop target: the one light surface in this column, and the page's only action. */}
        <div className="light motion-rise rounded-xl bg-card p-2.5 text-foreground" style={delay(120)}>
          {phase.kind === 'idle' || phase.kind === 'error' ? (
          <div
            onDragOver={(event) => {
              event.preventDefault()
              setDragging(true)
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
            className={cn(
              'flex flex-col items-center gap-5 rounded-lg border border-dashed border-input px-8 py-12 text-center transition-colors duration-150 2xl:flex-row 2xl:text-left',
              dragging ? 'border-highlight bg-highlight/5' : 'bg-subtle',
            )}
          >
            <FileSpreadsheet className="size-9 shrink-0 text-muted-foreground" strokeWidth={1.5} aria-hidden />
            <div className="min-w-0 flex-1 space-y-1">
              <p className="text-lg font-semibold tracking-[-0.02em]">Drop the export here</p>
              <p className="text-sm text-muted-foreground">.xlsx or .csv from Ads Manager · up to {MAX_UPLOAD_MB} MB</p>
            </div>
            <Button size="lg" className="h-11 shrink-0 px-5 text-[15px]" onClick={() => inputRef.current?.click()}>
              <Upload data-icon="inline-start" />
              Choose file
            </Button>
            <input
              ref={inputRef}
              type="file"
              accept={ACCEPTED_EXTENSIONS.join(',')}
              className="sr-only"
              aria-label="Choose an export file"
              onChange={(event) => {
                const file = event.target.files?.[0]
                if (file) void submit(file)
              }}
            />
          </div>
        ) : (
          <Progress phase={phase} />
        )}

          {phase.kind === 'error' && <ErrorGuide guide={phase.guide} fileName={phase.fileName} onRetry={() => inputRef.current?.click()} />}
        </div>

        <details className="motion-rise group" style={delay(180)}>
          <summary className="flex cursor-pointer list-none items-center gap-2 text-[15px] font-medium text-foreground marker:hidden">
            How to export from Ads Manager
            <ChevronDown className="size-4 text-muted-foreground transition-transform duration-200 group-open:rotate-180" aria-hidden />
          </summary>
          <ol className="mt-3 list-decimal space-y-2 pl-5 text-[15px] leading-relaxed text-secondary-foreground marker:text-muted-foreground">
            <li>Open Ads Manager → Reports and choose your date range.</li>
            <li>Add Breakdown → By delivery → Platform or Age to compare segments, and By time → Day for trends.</li>
            <li>Include the Link clicks and Purchases conversion value columns for link CTR and ROAS.</li>
            <li>Export → Excel (.xlsx) or CSV, then drop the file above.</li>
          </ol>
        </details>
      </div>

      <div className="motion-rise" style={delay(240)}>
        <ExportToReport />
      </div>
    </div>
  )
}

function Progress({ phase }: { phase: Extract<Phase, { kind: 'uploading' | 'processing' | 'opening' }> }) {
  const order = ['uploading', 'processing', 'opening'] as const
  const current = order.indexOf(phase.kind)
  const steps = [
    { label: 'Uploading file', detail: phase.kind === 'uploading' ? `${Math.round(phase.fraction * 100)}%` : null },
    { label: 'Checking and reading the export', detail: null },
    { label: 'Opening the report', detail: null },
  ]
  return (
    <div className="space-y-7 px-6 py-8" role="status" aria-live="polite">
      <div className="space-y-1.5">
        <p className="text-xl font-semibold tracking-[-0.02em]">Preparing your report</p>
        <p className="truncate text-[15px] text-muted-foreground" title={phase.fileName}>{phase.fileName}</p>
      </div>
      <ol className="space-y-5 text-[15px]">
        {steps.map((step, index) => {
          const done = index < current
          const active = index === current
          return (
            <li key={step.label} className="flex items-center gap-3">
              <span
                className={cn(
                  'flex size-6 shrink-0 items-center justify-center rounded-full border',
                  done && 'border-primary bg-primary text-primary-foreground',
                  active && 'border-highlight text-highlight',
                  !done && !active && 'text-input',
                )}
              >
                {done ? <Check className="size-3.5" /> : active ? <LoaderCircle className="size-3.5 animate-spin" /> : <span className="size-1.5 rounded-full bg-current" />}
              </span>
              <span className={cn(active || done ? 'text-foreground' : 'text-muted-foreground')}>{step.label}</span>
              {step.detail && <span className="ml-auto text-xs text-muted-foreground figures">{step.detail}</span>}
            </li>
          )
        })}
      </ol>
      {phase.kind === 'uploading' && (
        <div className="h-1 overflow-hidden rounded-full bg-secondary">
          <div className="h-full rounded-full bg-highlight transition-[width] duration-200" style={{ width: `${Math.max(3, phase.fraction * 100)}%` }} />
        </div>
      )}
    </div>
  )
}

function ErrorGuide({ guide, fileName, onRetry }: { guide: Guide; fileName: string | null; onRetry: () => void }) {
  return (
    <div className="mt-2 space-y-3 rounded-md border border-destructive/25 bg-destructive/[0.03] p-4" role="alert">
      <div className="flex gap-2.5">
        <CircleAlert className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden />
        <div className="min-w-0 space-y-1">
          <p className="text-sm font-semibold">{guide.title}</p>
          <p className="text-[13px] text-secondary-foreground text-pretty">
            {fileName && <span className="font-medium">{fileName}: </span>}
            {guide.detail}
          </p>
        </div>
      </div>
      <ul className="space-y-1.5 pl-6.5 text-[13px] text-secondary-foreground">
        {guide.steps.map((step) =>
          step === API_COMMAND ? (
            <li key={step}>
              <code className="block overflow-x-auto rounded bg-secondary px-2 py-1.5 font-mono text-xs text-foreground">{step}</code>
            </li>
          ) : (
            <li key={step} className="list-disc text-pretty">{step}</li>
          ),
        )}
      </ul>
      <div className="pl-6.5">
        <Button size="sm" variant="outline" onClick={onRetry}>
          <RotateCcw data-icon="inline-start" />
          Choose another file
        </Button>
      </div>
    </div>
  )
}

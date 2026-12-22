import { CircleUser, FileDown, LoaderCircle, LogOut, Upload } from 'lucide-react'

import logo from '@/assets/digimediagrow-logo.png'

import { DataNotesButton } from '@/components/dashboard/DataNotes'
import { DateRangePicker } from '@/components/dashboard/DateRangePicker'
import { Button } from '@/components/ui/button'
import { formatPeriod, formatTime } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { DatasetInfo } from '@/types/report'

export type SyncState = 'idle' | 'syncing' | 'synced' | 'error'

const SYNC_LABEL: Record<SyncState, string> = {
  idle: 'No report loaded',
  syncing: 'Updating',
  synced: 'Up to date',
  error: 'Update failed',
}

/** Who is signed in, where the host asks people to sign in. */
export interface Account {
  username: string
  onSignOut: () => void
}

interface AppBarProps {
  dataset: DatasetInfo | null
  sync: SyncState
  /** A new view is loading: shown as a thin moving line on the bar's lower edge. */
  busy?: boolean
  account?: Account | null
  onNewUpload: () => void
  /** Downloads the full-account PDF; the button shows only where a report is loaded. */
  onDownload?: () => void
  downloading?: boolean
}

/** The brand mark shared by the app bar and the sign-in screen. */
export function Wordmark() {
  return (
    <div className="flex items-center gap-3">
      <img src={logo} alt="" width={34} height={34} className="size-[34px] shrink-0" />
      <span className="text-[17px] font-semibold tracking-[-0.02em]">DigiMediaGrow</span>
      <span aria-hidden className="hidden h-4 w-px bg-input sm:block" />
      <span className="hidden text-[15px] text-muted-foreground sm:block">Ads reporting</span>
    </div>
  )
}

/** Sits on the masthead field: wordmark, status, data notes, one action. */
export function AppBar({ dataset, sync, busy = false, account = null, onNewUpload, onDownload, downloading = false }: AppBarProps) {
  return (
    <header className="dark sticky top-0 z-30 border-b bg-masthead text-foreground">
      <div
        aria-hidden
        className={cn('absolute inset-x-0 -bottom-px h-0.5 overflow-hidden transition-opacity duration-200', busy ? 'opacity-100' : 'opacity-0')}
      >
        <div className="motion-progress h-full w-1/4 bg-ring" />
      </div>
      <div className="mx-auto flex h-16 max-w-[1600px] items-center gap-4 px-4 sm:px-8">
        <Wordmark />

        <div className="ml-auto flex items-center gap-1 sm:gap-3">
          <span className="hidden items-center gap-2 text-[13px] text-muted-foreground sm:flex" role="status">
            <span
              aria-hidden
              className={cn(
                'size-2 rounded-full',
                sync === 'synced' && 'bg-status-good',
                sync === 'syncing' && 'animate-pulse bg-ring',
                sync === 'error' && 'bg-destructive',
                sync === 'idle' && 'bg-input',
              )}
            />
            {SYNC_LABEL[sync]}
          </span>
          {dataset && <DataNotesButton dataset={dataset} />}
          {dataset && onDownload && (
            <Button variant="outline" onClick={onDownload} disabled={downloading} aria-busy={downloading} aria-label={downloading ? 'Preparing the PDF' : 'Download PDF report'}>
              {downloading ? <LoaderCircle data-icon="inline-start" className="animate-spin" /> : <FileDown data-icon="inline-start" />}
              <span className="hidden sm:inline">{downloading ? 'Preparing…' : 'Download PDF'}</span>
            </Button>
          )}
          {dataset && (
            <Button variant="outline" onClick={onNewUpload} aria-label="New upload">
              <Upload data-icon="inline-start" />
              <span className="hidden sm:inline">New upload</span>
            </Button>
          )}
          {account && (
            <>
              <span aria-hidden className="hidden h-4 w-px bg-input md:block" />
              <span className="hidden max-w-[16ch] items-center gap-2 truncate text-[13px] text-muted-foreground md:flex" title={account.username}>
                <CircleUser className="size-4 shrink-0" aria-hidden />
                <span className="truncate">{account.username}</span>
              </span>
              <Button variant="ghost" onClick={account.onSignOut} aria-label={`Sign out ${account.username}`}>
                <LogOut data-icon="inline-start" />
                <span className="hidden sm:inline">Sign out</span>
              </Button>
            </>
          )}
        </div>
      </div>
    </header>
  )
}

interface PageHeaderProps {
  dataset: DatasetInfo
  fileName: string | null
  since: string | null
  until: string | null
  daily: boolean
  onDateChange: (range: { since: string | null; until: string | null }) => void
}

/** The report's title block, set large on the masthead field. */
export function PageHeader({ dataset, fileName, since, until, daily, onDateChange }: PageHeaderProps) {
  const details = [
    `${dataset.campaigns.length} campaign${dataset.campaigns.length === 1 ? '' : 's'}`,
    fileName ?? 'Uploaded export',
    `available until ${formatTime(dataset.expires_at)}`,
  ]

  return (
    <div className="motion-rise flex flex-wrap items-end justify-between gap-x-10 gap-y-5">
      <div className="min-w-0 space-y-3">
        <h1 className="text-[34px] leading-[1.05] font-semibold tracking-[-0.035em] text-balance sm:text-[42px]">
          {dataset.account_name ?? 'Meta Ads performance'}
        </h1>
        <p className="text-[15px] text-muted-foreground">
          <span className="font-medium text-foreground">Meta Ads · {formatPeriod(dataset.reporting_start, dataset.reporting_end)}</span>
          {details.map((detail) => (
            <span key={detail}>
              <span aria-hidden className="mx-2.5 opacity-40">·</span>
              {detail}
            </span>
          ))}
        </p>
      </div>
      <DateRangePicker
        min={dataset.reporting_start}
        max={dataset.reporting_end}
        since={since}
        until={until}
        daily={daily}
        onChange={onDateChange}
      />
    </div>
  )
}

import { CircleAlert } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import type { DatasetInfo } from '@/types/report'

function dataNotes(dataset: DatasetInfo): string[] {
  const notes = [...dataset.warnings]
  if (dataset.clicks_source === 'derived_from_cpc_all' && !dataset.has_link_clicks) {
    notes.unshift('Clicks are all clicks, worked out as amount spent ÷ CPC (all). Add the Link clicks column to the export for link CTR.')
  }
  if (!dataset.breakdowns.length) {
    notes.push('No breakdown columns in this export. Add Platform, Age or Placement in Ads Manager to compare segments.')
  }
  return notes
}

/** Data-quality findings from the normalizer, one click away in the app bar. */
export function DataNotesButton({ dataset }: { dataset: DatasetInfo }) {
  const notes = dataNotes(dataset)
  if (notes.length === 0) return null
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="sm" className="gap-1.5 text-secondary-foreground">
          <CircleAlert className="text-status-warning" data-icon="inline-start" />
          Data notes
          <span className="rounded-full bg-secondary px-1.5 text-xs figures">{notes.length}</span>
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[min(26rem,calc(100vw-2rem))] p-0">
        <div className="border-b px-4 py-3">
          <p className="text-sm font-semibold">Data notes</p>
          <p className="text-xs text-muted-foreground">What the export is missing or where Meta's numbers disagree.</p>
        </div>
        <ul className="max-h-80 space-y-3 overflow-y-auto px-4 py-3 text-[13px] leading-relaxed text-secondary-foreground">
          {notes.map((note) => (
            <li key={note} className="flex gap-2.5">
              <span aria-hidden className="mt-2 size-1.5 shrink-0 rounded-full bg-status-warning" />
              <span className="text-pretty">{note}</span>
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  )
}

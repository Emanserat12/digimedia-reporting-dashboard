import { useState } from 'react'
import { CalendarDays, ChevronDown } from 'lucide-react'
import type { DateRange } from 'react-day-picker'

import { Button } from '@/components/ui/button'
import { Calendar } from '@/components/ui/calendar'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { formatPeriod } from '@/lib/format'
import { cn } from '@/lib/utils'

interface DateRangePickerProps {
  /** First and last day covered by the export (ISO). */
  min: string
  max: string
  since: string | null
  until: string | null
  /** False when the export is one total per campaign: only its full period has rows. */
  daily: boolean
  onChange: (range: { since: string | null; until: string | null }) => void
}

interface Range {
  from: Date
  to: Date
}

// ---------------------------------------------------------------------------- date helpers

/** ISO calendar dates as local dates, so no timezone can move the day. */
function toDate(iso: string): Date {
  const [y = 1970, m = 1, d = 1] = iso.split('-').map(Number)
  return new Date(y, m - 1, d)
}

function toIso(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

const day = (y: number, m: number, d: number) => new Date(y, m, d)
const addDays = (date: Date, days: number) => day(date.getFullYear(), date.getMonth(), date.getDate() + days)
const monthOf = (date: Date) => day(date.getFullYear(), date.getMonth(), 1)
const sameRange = (a: Range | null, b: Range | null) => Boolean(a && b && toIso(a.from) === toIso(b.from) && toIso(a.to) === toIso(b.to))

function clamp(range: Range, first: Date, last: Date): Range | null {
  const from = range.from < first ? first : range.from
  const to = range.to > last ? last : range.to
  return from > to ? null : { from, to }
}

const describe = (range: Range) => formatPeriod(toIso(range.from), toIso(range.to))

/** Two months ending with the month that holds ``date``. */
const viewEnding = (date: Date) => day(date.getFullYear(), date.getMonth() - 1, 1)

// ---------------------------------------------------------------------------- presets

type PresetId =
  | 'maximum' | 'today' | 'yesterday' | 'todayYesterday' | 'last7' | 'last14' | 'last28' | 'last30'
  | 'thisWeek' | 'lastWeek' | 'thisMonth' | 'lastMonth' | 'custom'

/**
 * Ads Manager's own presets. As there, "Last N days" ends yesterday (today is still
 * collecting data) and weeks start on Monday. Maximum is everything in the export.
 */
function presetRange(id: Exclude<PresetId, 'custom'>, today: Date, full: Range): Range {
  const yesterday = addDays(today, -1)
  const lastN = (n: number): Range => ({ from: addDays(today, -n), to: yesterday })
  const weekStart = addDays(today, -((today.getDay() + 6) % 7))
  switch (id) {
    case 'maximum': return full
    case 'today': return { from: today, to: today }
    case 'yesterday': return { from: yesterday, to: yesterday }
    case 'todayYesterday': return { from: yesterday, to: today }
    case 'last7': return lastN(7)
    case 'last14': return lastN(14)
    case 'last28': return lastN(28)
    case 'last30': return lastN(30)
    case 'thisWeek': return { from: weekStart, to: today }
    case 'lastWeek': return { from: addDays(weekStart, -7), to: addDays(weekStart, -1) }
    case 'thisMonth': return { from: monthOf(today), to: today }
    case 'lastMonth': return { from: day(today.getFullYear(), today.getMonth() - 1, 1), to: day(today.getFullYear(), today.getMonth(), 0) }
  }
}

const PRESETS: { id: PresetId; label: string }[] = [
  { id: 'today', label: 'Today' },
  { id: 'yesterday', label: 'Yesterday' },
  { id: 'todayYesterday', label: 'Today and yesterday' },
  { id: 'last7', label: 'Last 7 days' },
  { id: 'last14', label: 'Last 14 days' },
  { id: 'last28', label: 'Last 28 days' },
  { id: 'last30', label: 'Last 30 days' },
  { id: 'thisWeek', label: 'This week' },
  { id: 'lastWeek', label: 'Last week' },
  { id: 'thisMonth', label: 'This month' },
  { id: 'lastMonth', label: 'Last month' },
  { id: 'maximum', label: 'Maximum' },
  { id: 'custom', label: 'Custom' },
]

// ---------------------------------------------------------------------------- component

export function DateRangePicker({ min, max, since, until, daily, onChange }: DateRangePickerProps) {
  const [open, setOpen] = useState(false)
  // The presets are anchored on the day the page was opened; read once, not on every render.
  const [today] = useState(() => {
    const now = new Date()
    return day(now.getFullYear(), now.getMonth(), now.getDate())
  })
  const first = toDate(min)
  const last = toDate(max)
  const full: Range = { from: first, to: last }
  const applied: Range = { from: toDate(since ?? min), to: toDate(until ?? max) }

  const [presetId, setPresetId] = useState<PresetId>('maximum')
  const [draft, setDraft] = useState<DateRange | undefined>()
  const [month, setMonth] = useState<Date>(viewEnding(last))

  function openPicker() {
    const isFull = sameRange(applied, full)
    setPresetId(isFull ? 'maximum' : 'custom')
    setDraft(applied)
    setMonth(viewEnding(applied.to))
  }

  function choose(id: PresetId) {
    setPresetId(id)
    if (id === 'custom') {
      setDraft(undefined)
      return
    }
    const range = presetRange(id, today, full)
    setDraft(range)
    // Bring the chosen range into view, so every preset visibly changes the calendar.
    setMonth(viewEnding(range.to))
  }

  const selection: Range | null = draft?.from ? { from: draft.from, to: draft.to ?? draft.from } : null
  const usable = selection ? clamp(selection, first, last) : null
  const fullOnly = !daily && usable !== null && !sameRange(usable, full)
  const canApply = usable !== null && !fullOnly

  const note = !selection
    ? 'Pick a start day, then an end day.'
    : !usable
      ? `No data in this range. The export covers ${describe(full)}.`
      : fullOnly
        ? `This export holds one total for ${describe(full)}, so only Maximum can be shown. Export with Breakdown → By time → Day for other ranges.`
        : !sameRange(usable, selection)
          ? `Data exists for ${describe(usable)} only; the report will show those days.`
          : null

  function apply() {
    if (!canApply || !usable) return
    onChange(sameRange(usable, full) ? { since: null, until: null } : { since: toIso(usable.from), until: toIso(usable.to) })
    setOpen(false)
  }

  const label = sameRange(applied, full) ? `Maximum · ${describe(full)}` : describe(applied)

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (next) openPicker()
      }}
    >
      <PopoverTrigger asChild>
        <Button variant="outline" className="h-10 gap-2.5 px-3.5 text-[15px] font-medium">
          <CalendarDays className="size-4 opacity-70" aria-hidden />
          <span className="figures">{label}</span>
          <ChevronDown className="size-4 opacity-60" aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" sideOffset={8} className="w-fit max-w-[calc(100vw-2rem)] p-0">
        <div className="flex w-fit flex-col md:flex-row">
          <fieldset className="shrink-0 border-b py-3 md:w-52 md:border-r md:border-b-0">
            <legend className="sr-only">Date range</legend>
            <ul className="flex gap-0.5 overflow-x-auto px-2 md:flex-col md:overflow-visible">
              {PRESETS.map((preset) => {
                const active = presetId === preset.id
                return (
                  <li key={preset.id}>
                    <button
                      type="button"
                      role="radio"
                      aria-checked={active}
                      onClick={() => choose(preset.id)}
                      className={cn(
                        'flex w-full items-center gap-2.5 rounded-md px-2.5 py-[7px] text-left text-sm whitespace-nowrap transition-colors duration-150',
                        'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
                        active ? 'bg-highlight-soft font-medium text-foreground' : 'text-secondary-foreground hover:bg-secondary hover:text-foreground',
                      )}
                    >
                      <span
                        aria-hidden
                        className={cn(
                          'flex size-4 shrink-0 items-center justify-center rounded-full border transition-colors',
                          active ? 'border-highlight bg-highlight' : 'border-input bg-card',
                        )}
                      >
                        {active && <span className="size-1.5 rounded-full bg-white" />}
                      </span>
                      {preset.label}
                    </button>
                  </li>
                )
              })}
            </ul>
          </fieldset>

          <div className="p-5">
            <Calendar
              mode="range"
              selected={draft}
              onSelect={(range, clicked) => {
                setPresetId('custom')
                // Two clicks, always: with a range already picked, the next click starts a new one.
                setDraft((previous) => (previous?.from && previous.to ? { from: clicked, to: undefined } : range))
              }}
              month={month}
              onMonthChange={setMonth}
              numberOfMonths={2}
              endMonth={today}
              disabled={{ after: today }}
              modifiers={{ noData: (date: Date) => date < first || date > last }}
              modifiersClassNames={{ noData: '[&>button]:text-muted-foreground/45' }}
              weekStartsOn={1}
            />
          </div>
        </div>

        {/* w-0 + min-w-full: the footer takes the panel's width instead of stretching it. */}
        <div className="flex w-0 min-w-full flex-wrap items-center gap-x-4 gap-y-2 border-t px-5 py-3.5">
          <div className="min-w-56 flex-1 space-y-0.5">
            <p className="text-sm font-medium figures">{selection ? describe(selection) : 'No range selected'}</p>
            {note && <p className="text-[13px] leading-snug text-muted-foreground text-pretty">{note}</p>}
          </div>
          <div className="flex items-center gap-2">
            <Button variant="ghost" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button disabled={!canApply} onClick={apply}>
              Update
            </Button>
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )
}

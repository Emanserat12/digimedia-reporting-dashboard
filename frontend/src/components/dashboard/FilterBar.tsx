import { useState } from 'react'
import { Check, ChevronsUpDown, X } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from '@/components/ui/command'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import type { DashboardState, StatePatch } from '@/hooks/useDashboardState'
import { truncate } from '@/lib/format'
import { FAMILY_LABEL, dimensionValueColor, dimensionValueLabel } from '@/lib/platforms'
import { cn } from '@/lib/utils'
import type { DatasetInfo, DimensionInfo, ResultFamily } from '@/types/report'

interface FilterBarProps {
  dataset: DatasetInfo
  state: DashboardState
  hasFilters: boolean
  onChange: (patch: StatePatch) => void
  onReset: () => void
}

const CAMPAIGN_VIEW = '__campaigns__'
const MAX_CHIPS = 12
const MAX_SEGMENTS = 4

export function FilterBar({ dataset, state, hasFilters, onChange, onReset }: FilterBarProps) {
  const dimension = dataset.dimensions.find((d) => d.key === state.breakdown)
  const selectedValues = state.breakdown ? (state.filters[state.breakdown] ?? []) : []
  const setValues = (values: string[]) =>
    state.breakdown && onChange({ filters: { ...state.filters, [state.breakdown]: values } })

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <BreakdownPicker dataset={dataset} value={state.breakdown} onChange={(breakdown) => onChange({ breakdown })} />
        <MultiPicker
          noun="campaigns"
          allLabel="All campaigns"
          options={dataset.campaigns}
          selected={state.campaign}
          onChange={(campaign) => onChange({ campaign })}
        />
        {dataset.families.length > 1 && (
          <FamilyChips families={dataset.families} selected={state.family} onChange={(family) => onChange({ family })} />
        )}
        {hasFilters && (
          <Button variant="ghost" className="ml-auto text-muted-foreground" onClick={onReset}>
            <X data-icon="inline-start" />
            Clear filters
          </Button>
        )}
      </div>

      {dimension &&
        (dimension.values.length <= MAX_CHIPS ? (
          <ValueChips dimension={dimension} selected={selectedValues} onChange={setValues} />
        ) : (
          <MultiPicker
            noun={dimension.label.toLowerCase()}
            allLabel={`All ${dimension.label.toLowerCase()} values`}
            options={dimension.values}
            selected={selectedValues}
            onChange={setValues}
          />
        ))}
    </div>
  )
}

function BreakdownPicker({ dataset, value, onChange }: { dataset: DatasetInfo; value: string | null; onChange: (key: string | null) => void }) {
  const [open, setOpen] = useState(false)
  const options = [{ key: CAMPAIGN_VIEW, label: 'Campaigns' }, ...dataset.dimensions.map((d) => ({ key: d.key, label: d.label }))]
  const current = value ?? CAMPAIGN_VIEW
  const select = (key: string) => onChange(key === CAMPAIGN_VIEW ? null : key)

  if (options.length <= MAX_SEGMENTS) {
    return (
      <ToggleGroup type="single" variant="segmented" spacing={0.5} value={current} onValueChange={(v) => v && select(v)} aria-label="View by">
        {options.map((option) => (
          <ToggleGroupItem key={option.key} value={option.key}>
            {option.label}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
    )
  }

  const label = options.find((o) => o.key === current)?.label ?? 'Campaigns'
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="outline" role="combobox" aria-expanded={open} aria-label="View by" className="h-9 gap-2">
          <span className="text-muted-foreground">View by</span>
          <span>{label}</span>
          <ChevronsUpDown className="opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-56 p-0" align="start">
        <Command>
          <CommandList>
            <CommandGroup>
              {options.map((option) => (
                <CommandItem
                  key={option.key}
                  value={option.label}
                  data-checked={option.key === current}
                  className={cn(option.key === current && 'font-medium text-foreground')}
                  onSelect={() => {
                    select(option.key)
                    setOpen(false)
                  }}
                >
                  {option.label}
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}

function Chip({ active, color, label, onClick }: { active: boolean; color?: string | null; label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        'inline-flex h-8 items-center gap-1.5 rounded-md border px-3 text-[13px] font-medium transition-[color,background-color,border-color] duration-150',
        'focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-background focus-visible:outline-none',
        'active:translate-y-px',
        active
          ? 'border-primary bg-primary text-primary-foreground hover:bg-primary/90'
          : 'border-border bg-card text-muted-foreground hover:border-foreground/20 hover:text-foreground',
      )}
    >
      {active ? (
        <Check aria-hidden className="size-3" />
      ) : (
        color && <span aria-hidden className="size-2 rounded-full" style={{ backgroundColor: color }} />
      )}
      {label}
    </button>
  )
}

function ValueChips({ dimension, selected, onChange }: { dimension: DimensionInfo; selected: string[]; onChange: (values: string[]) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label={dimension.label}>
      <span className="mr-1.5 text-[13px] text-muted-foreground">{dimension.label}</span>
      {dimension.values.map((value) => {
        const active = selected.includes(value)
        return (
          <Chip
            key={value}
            active={active}
            color={dimensionValueColor(dimension, value)}
            label={dimensionValueLabel(dimension.key, value)}
            onClick={() => onChange(active ? selected.filter((v) => v !== value) : [...selected, value])}
          />
        )
      })}
    </div>
  )
}

function FamilyChips({ families, selected, onChange }: { families: ResultFamily[]; selected: ResultFamily[]; onChange: (families: ResultFamily[]) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Result types">
      {families.map((family) => {
        const active = selected.includes(family)
        return (
          <Chip
            key={family}
            active={active}
            label={FAMILY_LABEL[family].plural}
            onClick={() => onChange(active ? selected.filter((f) => f !== family) : [...selected, family])}
          />
        )
      })}
    </div>
  )
}

interface MultiPickerProps {
  noun: string
  allLabel: string
  options: string[]
  selected: string[]
  onChange: (selected: string[]) => void
}

function MultiPicker({ noun, allLabel, options, selected, onChange }: MultiPickerProps) {
  const [open, setOpen] = useState(false)
  const label =
    selected.length === 0 ? allLabel : selected.length === 1 ? truncate(selected[0] ?? '', 32) : `${selected.length} ${noun}`

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          role="combobox"
          aria-expanded={open}
          className={cn('h-9 max-w-[20rem] justify-between gap-2', selected.length > 0 && 'border-foreground/40 text-foreground')}
        >
          <span className="truncate">{label}</span>
          {selected.length > 1 && <Badge variant="secondary">{selected.length}</Badge>}
          <ChevronsUpDown className="opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-[22rem] p-0" align="start">
        {/* Typing filters locally; only a selection changes the URL and, after the debounce, the request. */}
        <Command>
          <CommandInput placeholder={`Search ${noun}…`} />
          <CommandList>
            <CommandEmpty>Nothing matches.</CommandEmpty>
            <CommandGroup>
              {options.map((option) => {
                const checked = selected.includes(option)
                return (
                  <CommandItem
                    key={option}
                    value={option}
                    data-checked={checked}
                    className={cn(checked && 'font-medium text-foreground')}
                    onSelect={() => onChange(checked ? selected.filter((c) => c !== option) : [...selected, option])}
                  >
                    <span className="truncate">{option}</span>
                  </CommandItem>
                )
              })}
            </CommandGroup>
          </CommandList>
        </Command>
        {selected.length > 0 && (
          <div className="border-t p-1">
            <Button variant="ghost" size="sm" className="w-full" onClick={() => onChange([])}>
              Clear selection
            </Button>
          </div>
        )}
      </PopoverContent>
    </Popover>
  )
}

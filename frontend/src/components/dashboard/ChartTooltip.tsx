import type { ReactNode } from 'react'

export interface TooltipLine {
  label: string
  value: string
  color?: string
}

/** Shared tooltip body: text stays in text tokens, identity rides on the colour key beside it. */
export function TooltipCard({ title, lines }: { title: ReactNode; lines: TooltipLine[] }) {
  return (
    <div className="min-w-48 rounded-lg border bg-popover px-3.5 py-2.5 text-[13px] text-popover-foreground shadow-lg">
      <div className="mb-1.5 max-w-72 font-medium text-pretty">{title}</div>
      <div className="space-y-1">
        {lines.map((line) => (
          <div key={line.label} className="flex items-center gap-2">
            {line.color && <span aria-hidden className="size-2 shrink-0 rounded-[2px]" style={{ backgroundColor: line.color }} />}
            <span className="text-muted-foreground">{line.label}</span>
            <span className="ml-auto pl-4 font-medium tabular-nums">{line.value}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

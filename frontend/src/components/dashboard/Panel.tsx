import type { ReactNode } from 'react'

import { delay } from '@/lib/motion'
import { cn } from '@/lib/utils'

interface PanelProps {
  title?: ReactNode
  description?: ReactNode
  action?: ReactNode
  className?: string
  bodyClassName?: string
  /** Entrance delay in ms, so panels arrive after the figures above them. */
  enterDelay?: number
  children: ReactNode
}

/** The one container on the page: a white surface on the grey canvas, no outline or rules. */
export function Panel({ title, description, action, className, bodyClassName, enterDelay = 240, children }: PanelProps) {
  return (
    <section className={cn('motion-rise flex min-w-0 flex-col rounded-xl bg-card', className)} style={delay(enterDelay)}>
      {(title || action) && (
        <header className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3 px-6 pt-6 pb-1">
          <div className="min-w-0 space-y-1">
            {title && <h2 className="text-[19px] leading-tight font-semibold tracking-[-0.025em]">{title}</h2>}
            {description && <p className="text-sm text-muted-foreground text-pretty">{description}</p>}
          </div>
          {action}
        </header>
      )}
      <div className={cn('min-w-0 flex-1 p-6', bodyClassName)}>{children}</div>
    </section>
  )
}

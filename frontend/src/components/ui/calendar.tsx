import type { ComponentProps } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { DayPicker } from 'react-day-picker'

import { cn } from '@/lib/utils'

/** react-day-picker styled with the dashboard tokens (its own stylesheet is not loaded). */
export function Calendar({ className, classNames, ...props }: ComponentProps<typeof DayPicker>) {
  return (
    <DayPicker
      showOutsideDays={false}
      className={cn('relative', className)}
      classNames={{
        months: 'flex flex-col gap-8 sm:flex-row',
        month: 'space-y-4',
        month_caption: 'flex h-9 items-center justify-center',
        caption_label: 'text-[15px] font-semibold tracking-[-0.01em]',
        nav: 'absolute inset-x-0 top-0 z-10 flex h-9 items-center justify-between',
        // react-day-picker marks unavailable months with aria-disabled, not the disabled attribute.
        button_previous:
          'inline-flex size-9 items-center justify-center rounded-md text-secondary-foreground transition-colors hover:bg-secondary hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none aria-disabled:pointer-events-none aria-disabled:opacity-25',
        button_next:
          'inline-flex size-9 items-center justify-center rounded-md text-secondary-foreground transition-colors hover:bg-secondary hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none aria-disabled:pointer-events-none aria-disabled:opacity-25',
        month_grid: 'border-collapse',
        weekdays: 'flex',
        weekday: 'w-10 pb-2 text-[12px] font-medium text-muted-foreground',
        week: 'mt-0.5 flex',
        day: 'size-10 p-0 text-center text-sm',
        // Range: a light accent band through the days, solid round caps on the first and last.
        day_button:
          'mx-auto inline-flex size-9 items-center justify-center rounded-full figures text-foreground transition-colors duration-150 hover:bg-secondary focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
        // The caps keep white text even on a day the page dims for having no data.
        range_start:
          'rounded-l-full bg-highlight-soft [&>button]:bg-primary [&>button]:font-semibold [&>button]:text-primary-foreground! [&>button]:hover:bg-primary',
        range_end:
          'rounded-r-full bg-highlight-soft [&>button]:bg-primary [&>button]:font-semibold [&>button]:text-primary-foreground! [&>button]:hover:bg-primary',
        // Round the band where a week wraps, so each row reads as one capsule.
        range_middle: 'bg-highlight-soft first:rounded-l-full last:rounded-r-full [&>button]:hover:bg-highlight/15',
        selected: '',
        today: '[&>button]:underline [&>button]:decoration-2 [&>button]:underline-offset-[5px]',
        outside: 'text-muted-foreground/40',
        disabled: '[&>button]:pointer-events-none [&>button]:text-input',
        hidden: 'invisible',
        ...classNames,
      }}
      components={{
        Chevron: ({ orientation }) =>
          orientation === 'left' ? <ChevronLeft className="size-4" aria-hidden /> : <ChevronRight className="size-4" aria-hidden />,
      }}
      {...props}
    />
  )
}

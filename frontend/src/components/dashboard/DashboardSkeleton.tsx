import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'

/** Same frame as the loaded report (masthead, overlapping band, panels), pulsing in place. */
export function DashboardSkeleton({ frame }: { frame: string }) {
  return (
    <div aria-busy="true" aria-label="Loading report">
      <div className="dark bg-masthead">
        <div className={cn(frame, 'space-y-8 pt-10 pb-28')}>
          <div className="space-y-3">
            <Skeleton className="h-10 w-80 max-w-full bg-secondary" />
            <Skeleton className="h-4 w-[28rem] max-w-full bg-secondary" />
          </div>
          <div className="flex gap-3">
            <Skeleton className="h-9 w-52 bg-secondary" />
            <Skeleton className="h-9 w-44 bg-secondary" />
          </div>
        </div>
      </div>
      <div className={cn(frame, 'relative -mt-20 space-y-6 pb-20')}>
        <div className="grid grid-cols-1 gap-px overflow-hidden rounded-xl bg-border sm:grid-cols-2 xl:grid-cols-6">
          {Array.from({ length: 5 }, (_, index) => (
            <div key={index} className={index === 0 ? 'space-y-3 bg-card p-6 sm:col-span-2' : 'space-y-3 bg-card p-6'}>
              <Skeleton className="h-4 w-28" />
              <Skeleton className="h-9 w-36" />
              <Skeleton className="h-3.5 w-44" />
            </div>
          ))}
        </div>
        <div className="grid gap-6 lg:grid-cols-5">
          <Skeleton className="h-[26rem] rounded-xl lg:col-span-3" />
          <Skeleton className="h-[26rem] rounded-xl lg:col-span-2" />
        </div>
        <Skeleton className="h-80 rounded-xl" />
      </div>
    </div>
  )
}

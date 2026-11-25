import logo from '@/assets/digimediagrow-logo.png'
import { formatPeriod } from '@/lib/format'
import type { DatasetInfo } from '@/types/report'

const preparedFormat = new Intl.DateTimeFormat('en-US', { month: 'long', day: 'numeric', year: 'numeric' })

/** The report's close: the agency's signature on the same charcoal field as the masthead. */
export function ReportFooter({ dataset }: { dataset: DatasetInfo }) {
  return (
    <footer className="dark bg-masthead text-foreground">
      <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-x-10 gap-y-6 px-4 py-12 sm:px-8">
        <div className="flex items-center gap-4">
          <img src={logo} alt="" width={48} height={48} className="size-12 shrink-0" />
          <div>
            <p className="text-[22px] leading-tight font-semibold tracking-[-0.03em]">Prepared by DigiMediaGrow</p>
            <p className="mt-1 text-[15px] text-muted-foreground">Meta Ads performance report</p>
          </div>
        </div>
        <dl className="grid grid-cols-2 gap-x-10 gap-y-1 text-[15px] sm:flex sm:gap-12">
          <div>
            <dt className="text-muted-foreground">Client</dt>
            <dd className="font-medium">{dataset.account_name ?? 'Meta Ads account'}</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Period</dt>
            <dd className="font-medium">{formatPeriod(dataset.reporting_start, dataset.reporting_end)}</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Prepared</dt>
            <dd className="font-medium">{preparedFormat.format(new Date())}</dd>
          </div>
        </dl>
      </div>
    </footer>
  )
}

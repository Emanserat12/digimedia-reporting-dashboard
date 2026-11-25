const LOCALE = 'en-US'

export interface Formatters {
  currency: (value: number) => string
  currencyCompact: (value: number) => string
  integer: (value: number) => string
  compact: (value: number) => string
  percent: (value: number) => string
  decimal: (value: number) => string
}

function currencyFormat(currency: string | null, options: Intl.NumberFormatOptions): Intl.NumberFormat {
  if (currency) {
    try {
      return new Intl.NumberFormat(LOCALE, { style: 'currency', currency, ...options })
    } catch {
      // Unknown ISO code from the export header: fall through to a plain number.
    }
  }
  return new Intl.NumberFormat(LOCALE, options)
}

/** Formatting is derived from the export's own currency (``Amount spent (USD)``), never assumed. */
export function createFormatters(currency: string | null): Formatters {
  const money = currencyFormat(currency, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  const moneyCompact = currencyFormat(currency, { notation: 'compact', maximumFractionDigits: 1 })
  const moneyWhole = currencyFormat(currency, { minimumFractionDigits: 0, maximumFractionDigits: 0 })
  const integer = new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 0 })
  const compact = new Intl.NumberFormat(LOCALE, { notation: 'compact', maximumFractionDigits: 1 })
  const decimal = new Intl.NumberFormat(LOCALE, { minimumFractionDigits: 2, maximumFractionDigits: 2 })

  return {
    currency: (value) => money.format(value),
    currencyCompact: (value) => (Math.abs(value) < 1000 ? moneyWhole.format(value) : moneyCompact.format(value)),
    integer: (value) => integer.format(value),
    compact: (value) => (Math.abs(value) < 1000 ? integer.format(value) : compact.format(value)),
    // Backend ratios are already ×100 (CTR = clicks / impressions × 100).
    percent: (value) => `${decimal.format(value)}%`,
    decimal: (value) => decimal.format(value),
  }
}

const dateFormat = new Intl.DateTimeFormat(LOCALE, { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })
const shortDateFormat = new Intl.DateTimeFormat(LOCALE, { month: 'short', day: 'numeric', timeZone: 'UTC' })
const timeFormat = new Intl.DateTimeFormat(LOCALE, { hour: 'numeric', minute: '2-digit' })

/** ISO ``YYYY-MM-DD`` dates are calendar dates: format in UTC so no timezone shifts the day. */
export function formatDate(iso: string): string {
  return dateFormat.format(new Date(`${iso}T00:00:00Z`))
}

export function formatShortDate(iso: string): string {
  return shortDateFormat.format(new Date(`${iso}T00:00:00Z`))
}

export function formatPeriod(start: string, end: string): string {
  return start === end ? formatDate(start) : `${formatShortDate(start)} – ${formatDate(end)}`
}

export function formatTime(isoDateTime: string): string {
  return timeFormat.format(new Date(isoDateTime))
}

export function truncate(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text
}

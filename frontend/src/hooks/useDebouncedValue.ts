import { useEffect, useState } from 'react'

/** Security policy §3.1: input changes settle for 350 ms before they may trigger a request. */
export const DEBOUNCE_MS = 350

export function useDebouncedValue<T>(value: T, delay: number = DEBOUNCE_MS): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay)
    return () => window.clearTimeout(timer)
  }, [value, delay])
  return debounced
}

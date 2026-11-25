import { useEffect, useRef, useState, useSyncExternalStore, type CSSProperties } from 'react'

const REDUCED = '(prefers-reduced-motion: reduce)'

function subscribe(onChange: () => void): () => void {
  const query = window.matchMedia(REDUCED)
  query.addEventListener('change', onChange)
  return () => query.removeEventListener('change', onChange)
}

/** True when the visitor asked the OS for less motion: every animation then shows its end state. */
export function useReducedMotion(): boolean {
  return useSyncExternalStore(subscribe, () => window.matchMedia(REDUCED).matches, () => false)
}

/** Inline style for a staggered entrance (pairs with the ``motion-*`` utility classes). */
export function delay(ms: number): CSSProperties {
  return { '--delay': `${ms}ms` } as CSSProperties
}

const easeOut = (t: number) => 1 - (1 - t) ** 3

/**
 * Counts from the previously shown value to ``target``: up from zero on first load, and
 * between old and new figures when a filter changes, so the eye follows what moved.
 */
export function useCountUp(target: number, duration = 750): number {
  const reduced = useReducedMotion()
  const [shown, setShown] = useState(reduced ? target : 0)
  const from = useRef(reduced ? target : 0)

  useEffect(() => {
    if (reduced || !Number.isFinite(target)) {
      from.current = target
      return
    }
    const start = from.current
    const began = performance.now()
    let frame = 0
    const tick = (now: number) => {
      const progress = Math.min(1, (now - began) / duration)
      const value = start + (target - start) * easeOut(progress)
      from.current = value
      setShown(value)
      if (progress < 1) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [target, duration, reduced])

  return reduced || !Number.isFinite(target) ? target : shown
}

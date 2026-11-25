import { useCallback, useEffect, useState } from 'react'

import { getSession, onSessionExpired, signOut as requestSignOut, SignInError } from '@/services/auth'

export type AuthState =
  /** Asking the server who this is. ``waking``: it is taking long enough to be a cold start. */
  | { phase: 'checking'; waking: boolean }
  | { phase: 'unreachable' }
  | { phase: 'signed-out'; notice: string | null }
  /** ``username`` is null where nothing asks people to sign in (local development, IAP). */
  | { phase: 'signed-in'; username: string | null }

const RETRY_EVERY_MS = 3_000
const GIVE_UP_AFTER_MS = 90_000 // a free host needs up to about a minute to wake from idle
const WAKING_AFTER_MS = 4_000
const FILE_NAME_KEY = 'dashboard:file-names'

/** Errors that mean "not up yet", as opposed to "no" from a running service. */
function isStarting(error: unknown): boolean {
  return error instanceof SignInError && (error.status === 0 || error.status === 502 || error.status === 503 || error.status === 504)
}

/**
 * Whether this browser is signed in. A cold-starting host is waited for rather than reported
 * as broken, and a 401 from any API call returns the page to sign-in.
 */
export function useAuth() {
  const [state, setState] = useState<AuthState>({ phase: 'checking', waking: false })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const started = Date.now()
    let timer: ReturnType<typeof setTimeout> | undefined

    const check = () => {
      getSession(controller.signal)
        .then((info) => {
          setState(info.authenticated ? { phase: 'signed-in', username: info.username } : { phase: 'signed-out', notice: null })
        })
        .catch((error: unknown) => {
          if (controller.signal.aborted) return
          const elapsed = Date.now() - started
          if (isStarting(error) && elapsed < GIVE_UP_AFTER_MS) {
            setState({ phase: 'checking', waking: elapsed >= WAKING_AFTER_MS })
            timer = setTimeout(check, RETRY_EVERY_MS)
          } else {
            setState({ phase: 'unreachable' })
          }
        })
    }

    check()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [attempt])

  useEffect(
    () =>
      onSessionExpired(() =>
        setState((current) =>
          current.phase === 'signed-in' && current.username !== null
            ? { phase: 'signed-out', notice: 'Your session ended, so you were signed out. Sign in again to carry on.' }
            : current,
        ),
      ),
    [],
  )

  const signedIn = useCallback((username: string | null) => setState({ phase: 'signed-in', username }), [])

  const signOut = useCallback(async () => {
    await requestSignOut()
    try {
      sessionStorage.removeItem(FILE_NAME_KEY)
    } catch {
      // Storage unavailable: nothing was kept.
    }
    // A report link must not outlive the person who opened it on a shared screen.
    window.history.replaceState(null, '', window.location.pathname)
    setState({ phase: 'signed-out', notice: null })
  }, [])

  const retry = useCallback(() => {
    setState({ phase: 'checking', waking: false })
    setAttempt((count) => count + 1)
  }, [])

  return { state, signedIn, signOut, retry }
}

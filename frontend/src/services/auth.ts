import axios, { type AxiosError } from 'axios'

export interface SessionInfo {
  /** False on hosts where something else (Google's IAP, a web server) is the gate. */
  auth_required: boolean
  authenticated: boolean
  username: string | null
}

/** A failed sign-in or session call, with what the sign-in screen needs to explain it. */
export class SignInError extends Error {
  readonly status: number
  /** Seconds until another attempt is accepted (status 429). */
  readonly retryAfterSeconds: number | null

  constructor(status: number, message: string, retryAfterSeconds: number | null = null) {
    super(message)
    this.name = 'SignInError'
    this.status = status
    this.retryAfterSeconds = retryAfterSeconds
  }
}

// Same origin by default, like the reporting client.
const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '')

const client = axios.create({ baseURL: `${API_ORIGIN}/api/v1/auth`, timeout: 30_000 })

function toError(error: AxiosError<{ detail?: unknown }>): SignInError {
  const status = error.response?.status ?? 0
  const detail = error.response?.data?.detail
  const retryAfter = Number(error.response?.headers?.['retry-after'])
  const message =
    typeof detail === 'string'
      ? detail
      : status === 0
        ? 'The service could not be reached. Check your internet connection and try again.'
        : 'Something went wrong. Try again in a moment.'
  return new SignInError(status, message, Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : null)
}

export async function getSession(signal?: AbortSignal): Promise<SessionInfo> {
  try {
    const response = await client.get<SessionInfo>('/session', { signal })
    return response.data
  } catch (error) {
    if (axios.isCancel(error)) throw error
    throw toError(error as AxiosError<{ detail?: unknown }>)
  }
}

export async function signIn(username: string, password: string): Promise<SessionInfo> {
  try {
    const response = await client.post<SessionInfo>('/login', { username, password })
    return response.data
  } catch (error) {
    throw toError(error as AxiosError<{ detail?: unknown }>)
  }
}

/** Best effort: whatever the server says, the page treats this browser as signed out. */
export async function signOut(): Promise<void> {
  try {
    await client.post('/logout')
  } catch {
    // The cookie also expires on its own; a failed call must not trap anyone in the app.
  }
}

const EXPIRED_EVENT = 'dashboard:session-expired'

/** The reporting client calls this when the API answers 401, so the page can return to sign-in. */
export function announceSessionExpired(): void {
  window.dispatchEvent(new Event(EXPIRED_EVENT))
}

export function onSessionExpired(listener: () => void): () => void {
  window.addEventListener(EXPIRED_EVENT, listener)
  return () => window.removeEventListener(EXPIRED_EVENT, listener)
}

import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { CircleAlert, Clock, Eye, EyeOff, FileSpreadsheet, LoaderCircle, LogIn, ShieldCheck, UserRound } from 'lucide-react'

import { MastheadField } from '@/components/dashboard/MastheadField'
import { Wordmark } from '@/components/dashboard/DashboardHeader'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { delay } from '@/lib/motion'
import { cn } from '@/lib/utils'
import { signIn, SignInError } from '@/services/auth'

const SUPPORT = 'DigiMediaGrow'
// The card sits inside the dark masthead, so the Input's `dark:` styles would otherwise apply
// and turn the fields grey; the card is light and its fields are white.
const FIELD = 'h-11 bg-card px-3 text-[15px] dark:bg-card dark:disabled:bg-secondary'

interface SignInProps {
  /** Why the person is here again, for example that their session ended. */
  notice?: string | null
  onSignedIn: (username: string | null) => void
}

type Problem = { kind: 'wrong' | 'locked' | 'other'; message: string }

function countdown(seconds: number): string {
  const minutes = Math.floor(seconds / 60)
  return `${minutes}:${String(seconds % 60).padStart(2, '0')}`
}

/** The sign-in screen: the same field of ink as the upload screen, with one light card to act on. */
export function SignIn({ notice, onSignedIn }: SignInProps) {
  const usernameRef = useRef<HTMLInputElement>(null)
  const passwordRef = useRef<HTMLInputElement>(null)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [reveal, setReveal] = useState(false)
  const [capsLock, setCapsLock] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [lockedUntil, setLockedUntil] = useState<number | null>(null)
  const [now, setNow] = useState(() => Date.now())

  const secondsLeft = lockedUntil ? Math.max(0, Math.ceil((lockedUntil - now) / 1000)) : 0
  const locked = secondsLeft > 0

  useEffect(() => {
    if (!lockedUntil) return
    const timer = setInterval(() => {
      const current = Date.now()
      setNow(current)
      if (current >= lockedUntil) {
        setLockedUntil(null)
        setProblem(null)
      }
    }, 1000)
    return () => clearInterval(timer)
  }, [lockedUntil])

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy || locked || !username.trim() || !password) return
    setBusy(true)
    setProblem(null)
    try {
      const session = await signIn(username.trim(), password)
      onSignedIn(session.username)
    } catch (error) {
      const failure = error instanceof SignInError ? error : new SignInError(0, 'Something went wrong. Try again in a moment.')
      setPassword('')
      if (failure.status === 429 && failure.retryAfterSeconds) {
        const until = Date.now() + failure.retryAfterSeconds * 1000
        setNow(Date.now())
        setLockedUntil(until)
        setProblem({ kind: 'locked', message: failure.message })
      } else {
        setProblem({ kind: failure.status === 401 ? 'wrong' : 'other', message: failure.message })
        passwordRef.current?.focus()
      }
    } finally {
      setBusy(false)
    }
  }

  function trackCapsLock(event: KeyboardEvent<HTMLInputElement>) {
    setCapsLock(event.getModifierState('CapsLock'))
  }

  const invalid = problem?.kind === 'wrong'

  return (
    <div className="dark relative min-h-screen overflow-hidden bg-masthead text-foreground">
      <MastheadField frequency={null} />

      <header className="relative border-b">
        <div className="mx-auto flex h-16 max-w-[1600px] items-center px-4 sm:px-8">
          <Wordmark />
        </div>
      </header>

      <main className="relative mx-auto max-w-[1600px] px-4 sm:px-8">
        <div className="grid min-h-[calc(100vh-4rem)] gap-12 py-12 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.08fr)] lg:items-center lg:gap-16 xl:gap-24">
          <div className="max-w-xl space-y-8">
            <div className="motion-rise space-y-5">
              <h1 className="text-[40px] leading-[1.02] font-semibold tracking-[-0.04em] text-balance sm:text-[52px]">
                Sign in to your reports
              </h1>
              <p className="text-lg leading-relaxed text-secondary-foreground text-pretty">
                Client figures stay private. Each person signs in with their own account, and reports are read in memory
                and discarded after 15 minutes without use.
              </p>
            </div>

            {notice && (
              <p
                className="motion-rise flex gap-2 rounded-md border border-status-warning/30 bg-status-warning/5 px-3 py-2.5 text-sm text-secondary-foreground"
                style={delay(60)}
                role="status"
              >
                <CircleAlert className="mt-0.5 size-4 shrink-0 text-status-warning" aria-hidden />
                {notice}
              </p>
            )}

            <ul className="motion-rise hidden space-y-3.5 text-[15px] text-secondary-foreground lg:block" style={delay(180)}>
              {[
                { icon: UserRound, text: 'A personal account for everyone on the team' },
                { icon: FileSpreadsheet, text: 'Exports are never written to disk or stored' },
                { icon: Clock, text: 'Signed out automatically after a period of inactivity' },
              ].map(({ icon: Icon, text }) => (
                <li key={text} className="flex items-center gap-3">
                  <Icon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                  {text}
                </li>
              ))}
            </ul>
          </div>

          <div className="light motion-rise rounded-xl bg-card p-2.5 text-foreground" style={delay(120)}>
            <form onSubmit={submit} noValidate aria-labelledby="sign-in-title" className="space-y-6 rounded-lg bg-subtle px-6 py-9 sm:px-10 sm:py-11">
              <div className="space-y-1.5">
                <h2 id="sign-in-title" className="flex items-center gap-2.5 text-xl font-semibold tracking-[-0.02em]">
                  <ShieldCheck className="size-5 text-muted-foreground" strokeWidth={1.75} aria-hidden />
                  Welcome back
                </h2>
                <p className="text-sm text-muted-foreground">Use the username and password DigiMediaGrow gave you.</p>
              </div>

              <div className="space-y-2">
                <label htmlFor="username" className="text-sm font-medium">
                  Username
                </label>
                <Input
                  ref={usernameRef}
                  id="username"
                  name="username"
                  type="text"
                  inputMode="text"
                  autoComplete="username"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck={false}
                  autoFocus
                  required
                  maxLength={128}
                  value={username}
                  onChange={(event) => setUsername(event.target.value)}
                  disabled={busy}
                  aria-invalid={invalid}
                  className={FIELD}
                />
              </div>

              <div className="space-y-2">
                <label htmlFor="password" className="text-sm font-medium">
                  Password
                </label>
                <div className="relative">
                  <Input
                    ref={passwordRef}
                    id="password"
                    name="password"
                    type={reveal ? 'text' : 'password'}
                    autoComplete="current-password"
                    autoCapitalize="none"
                    autoCorrect="off"
                    spellCheck={false}
                    required
                    maxLength={256}
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    onKeyDown={trackCapsLock}
                    onKeyUp={trackCapsLock}
                    onBlur={() => setCapsLock(false)}
                    disabled={busy}
                    aria-invalid={invalid}
                    aria-describedby={capsLock ? 'caps-lock-hint' : undefined}
                    className={cn(FIELD, 'pr-11')}
                  />
                  <button
                    type="button"
                    onClick={() => setReveal((shown) => !shown)}
                    aria-label={reveal ? 'Hide password' : 'Show password'}
                    aria-pressed={reveal}
                    className="absolute inset-y-0 right-0 flex w-11 items-center justify-center rounded-r-lg text-muted-foreground outline-none transition-colors hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
                  >
                    {reveal ? <EyeOff className="size-4" aria-hidden /> : <Eye className="size-4" aria-hidden />}
                  </button>
                </div>
                {capsLock && (
                  <p id="caps-lock-hint" className="text-[13px] text-status-warning">
                    Caps Lock is on.
                  </p>
                )}
              </div>

              <div aria-live="polite">
                {problem && (
                  <div
                    className={cn(
                      'flex gap-2.5 rounded-md border p-3 text-sm',
                      problem.kind === 'locked' ? 'border-status-warning/30 bg-status-warning/5' : 'border-destructive/25 bg-destructive/[0.03]',
                    )}
                    role="alert"
                  >
                    <CircleAlert
                      className={cn('mt-0.5 size-4 shrink-0', problem.kind === 'locked' ? 'text-status-warning' : 'text-destructive')}
                      aria-hidden
                    />
                    <p className="min-w-0 text-secondary-foreground text-pretty">{problem.message}</p>
                  </div>
                )}
              </div>

              <Button type="submit" size="lg" className="h-11 w-full text-[15px]" disabled={busy || locked || !username.trim() || !password}>
                {busy ? (
                  <>
                    <LoaderCircle data-icon="inline-start" className="animate-spin" />
                    Signing in
                  </>
                ) : locked ? (
                  <span className="figures">Try again in {countdown(secondsLeft)}</span>
                ) : (
                  <>
                    <LogIn data-icon="inline-start" />
                    Sign in
                  </>
                )}
              </Button>

              <p className="text-center text-[13px] text-muted-foreground">
                Forgotten your password, or need an account? Contact {SUPPORT}.
              </p>
            </form>
          </div>
        </div>
      </main>
    </div>
  )
}

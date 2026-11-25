import type { ReactNode } from 'react'
import { CircleAlert, LoaderCircle } from 'lucide-react'

import { SignIn } from '@/components/auth/SignIn'
import { Wordmark, type Account } from '@/components/dashboard/DashboardHeader'
import { MastheadField } from '@/components/dashboard/MastheadField'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/hooks/useAuth'

interface AuthGateProps {
  /** The dashboard. ``account`` is null where nothing asks people to sign in. */
  children: (account: Account | null) => ReactNode
}

/** Shows the sign-in screen until the server says this browser is signed in. */
export function AuthGate({ children }: AuthGateProps) {
  const { state, signedIn, signOut, retry } = useAuth()

  if (state.phase === 'signed-in') {
    return <>{children(state.username ? { username: state.username, onSignOut: () => void signOut() } : null)}</>
  }
  if (state.phase === 'signed-out') {
    return <SignIn notice={state.notice} onSignedIn={signedIn} />
  }
  return <Holding state={state} onRetry={retry} />
}

function Holding({ state, onRetry }: { state: { phase: 'checking'; waking: boolean } | { phase: 'unreachable' }; onRetry: () => void }) {
  const unreachable = state.phase === 'unreachable'
  return (
    <div className="dark relative min-h-screen overflow-hidden bg-masthead text-foreground">
      <MastheadField frequency={null} />
      <header className="relative border-b">
        <div className="mx-auto flex h-16 max-w-[1600px] items-center px-4 sm:px-8">
          <Wordmark />
        </div>
      </header>
      <main className="relative mx-auto flex min-h-[calc(100vh-4rem)] max-w-xl flex-col justify-center gap-4 px-4 sm:px-8" role="status" aria-live="polite">
        {unreachable ? (
          <>
            <CircleAlert className="size-6 text-status-warning" aria-hidden />
            <h1 className="text-[28px] leading-tight font-semibold tracking-[-0.03em]">The service is not responding</h1>
            <p className="text-[15px] text-secondary-foreground text-pretty">
              It did not answer after a minute. Check your internet connection and try again. If it keeps happening, contact DigiMediaGrow.
            </p>
            <div>
              <Button onClick={onRetry}>Try again</Button>
            </div>
          </>
        ) : (
          <>
            <LoaderCircle className="size-6 animate-spin text-ring" aria-hidden />
            <h1 className="text-[28px] leading-tight font-semibold tracking-[-0.03em]">
              {state.waking ? 'Waking the service up' : 'Loading'}
            </h1>
            {state.waking && (
              <p className="text-[15px] text-secondary-foreground text-pretty">
                It sleeps when nobody has used it for a while. This can take up to a minute, then you will see the sign-in screen.
              </p>
            )}
          </>
        )}
      </main>
    </div>
  )
}

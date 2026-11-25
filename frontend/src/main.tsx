import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import './index.css'
import App from './App.tsx'
import { AuthGate } from '@/components/auth/AuthGate'
import { TooltipProvider } from '@/components/ui/tooltip'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <TooltipProvider delayDuration={150}>
      <AuthGate>{(account) => <App account={account} />}</AuthGate>
    </TooltipProvider>
  </StrictMode>,
)

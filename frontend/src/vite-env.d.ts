/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Optional API origin for a dashboard hosted apart from its API (no trailing slash). */
  readonly VITE_API_BASE_URL?: string
}

import axios, { type AxiosError, type AxiosProgressEvent } from 'axios'

import { announceSessionExpired } from '@/services/auth'
import type { DatasetInfo, ReportQuery, ReportResponse, UploadResponse } from '@/types/report'

export const MAX_UPLOAD_BYTES = 7 * 1024 * 1024 // the backend cap; Netlify's proxy refuses bodies over ~8 MB
/** Developer builds explain fixes in terms of the local API; the live site speaks to clients. */
export const DEV_BUILD = import.meta.env.DEV
export const MAX_UPLOAD_MB = MAX_UPLOAD_BYTES / 1024 / 1024
export const ACCEPTED_EXTENSIONS = ['.xlsx', '.csv'] as const
/** Must match backend/app/api/v1/schemas.py SCHEMA_VERSION. */
export const SCHEMA_VERSION = 2

/** Status used when the API answers with an older response shape than this frontend reads. */
export const OUTDATED_API = -1

/** Every failed request is normalised to this, so components never parse Axios or FastAPI shapes. */
export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

// Same origin by default (a proxy forwards /api). VITE_API_BASE_URL, set at build time, points the
// dashboard at an API on another address instead, e.g. https://api.example.com (no trailing slash).
const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '')

const client = axios.create({
  baseURL: `${API_ORIGIN}/api/v1/reporting`,
  timeout: 60_000,
  // FastAPI reads repeated keys as lists: platform=a&platform=b.
  paramsSerializer: { indexes: null },
})

function hasCurrentSchema(data: unknown): boolean {
  if (!data || typeof data !== 'object') return false
  const record = data as { schema_version?: unknown; dataset?: { schema_version?: unknown } }
  return (record.schema_version ?? record.dataset?.schema_version) === SCHEMA_VERSION
}

client.interceptors.response.use(
  (response) => {
    // A downloaded file has no schema_version to check; its type is checked where it is read.
    if (response.config.responseType === 'blob') return response
    // An API process started before an update keeps serving the old shape; reading it would
    // crash the page. Fail loudly with the fix instead.
    if (!hasCurrentSchema(response.data)) {
      return Promise.reject(
        new ApiError(
          OUTDATED_API,
          DEV_BUILD
            ? 'The reporting API is running an older version of the code. Restart it with --reload, then refresh this page.'
            : 'The reporting service was just updated. Refresh this page to load the latest version.',
        ),
      )
    }
    return response
  },
  async (error: AxiosError<{ detail?: unknown }>) => {
    if (axios.isCancel(error)) return Promise.reject(error)
    const status = error.response?.status ?? 0
    // The session ended (idle, signed out elsewhere, or the account was removed): back to sign-in.
    if (status === 401) announceSessionExpired()
    const message =
      describeDetail(await errorDetail(error.response?.data)) ??
      (status === 0 ? 'The reporting service is unreachable. Check that the API is running.' : `Request failed (${status}).`)
    return Promise.reject(new ApiError(status, message))
  },
)

/** The ``detail`` of an error body; a download's error arrives as a Blob, so it is read as JSON first. */
async function errorDetail(data: unknown): Promise<unknown> {
  if (data instanceof Blob) {
    try {
      data = JSON.parse(await data.text())
    } catch {
      return null
    }
  }
  return data && typeof data === 'object' && 'detail' in data ? (data as { detail?: unknown }).detail : null
}

function describeDetail(detail: unknown): string | null {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (item && typeof item === 'object' && 'msg' in item ? String(item.msg) : null))
      .filter((message): message is string => Boolean(message))
    return messages.length ? messages.join(' ') : null
  }
  return null
}

/** Only non-default values: the request body, and the key that identifies a loaded view. */
export function toParams(query: ReportQuery): Record<string, string | string[]> {
  const params: Record<string, string | string[]> = {}
  if (query.breakdown.length) params.breakdown = query.breakdown
  if (query.filter.length) params.filter = query.filter
  if (query.campaign.length) params.campaign = query.campaign
  if (query.objective.length) params.objective = query.objective
  if (query.family.length) params.family = query.family
  if (query.since) params.since = query.since
  if (query.until) params.until = query.until
  if (query.sort !== 'amount_spent') params.sort = query.sort
  if (query.order !== 'desc') params.order = query.order
  return params
}

/** Uploads open on the default view; filters are applied afterwards, never sent in the URL. */
export async function uploadExport(
  file: File,
  onProgress?: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<UploadResponse> {
  const form = new FormData()
  form.append('file', file)
  const response = await client.post<UploadResponse>('/upload', form, {
    signal,
    onUploadProgress: (event: AxiosProgressEvent) => {
      if (onProgress && event.total) onProgress(event.loaded / event.total)
    },
  })
  return response.data
}

export async function getDataset(datasetId: string, signal?: AbortSignal): Promise<DatasetInfo> {
  const response = await client.get<DatasetInfo>(`/datasets/${encodeURIComponent(datasetId)}`, { signal })
  return response.data
}

/**
 * The query travels in the request body, not the URL: hosting access logs record URLs, and
 * filters carry client data such as campaign names.
 */
export async function getReport(datasetId: string, query: ReportQuery, signal?: AbortSignal): Promise<ReportResponse> {
  const response = await client.post<ReportResponse>(`/datasets/${encodeURIComponent(datasetId)}/report`, toParams(query), {
    signal,
  })
  return response.data
}

export interface PdfDownload {
  blob: Blob
  fileName: string
}

/** Names that come from the server are reduced to a safe file name before the browser sees them. */
function safeFileName(header: unknown): string {
  const match = typeof header === 'string' ? /filename="([^"]+)"/.exec(header) : null
  const cleaned = (match?.[1] ?? '').replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^[.-]+/, '')
  return cleaned.toLowerCase().endsWith('.pdf') && cleaned.length > 4 ? cleaned : 'meta-ads-report.pdf'
}

/** The whole account as a PDF (the filters on screen are not sent: a client always gets the full report). */
export async function downloadReportPdf(datasetId: string, signal?: AbortSignal): Promise<PdfDownload> {
  const response = await client.post<Blob>(`/datasets/${encodeURIComponent(datasetId)}/export/pdf`, null, {
    responseType: 'blob',
    timeout: 120_000, // a long report is typeset on the server
    signal,
  })
  if (response.data.type !== 'application/pdf') {
    throw new ApiError(0, 'The report could not be prepared. Try again.')
  }
  return { blob: response.data, fileName: safeFileName(response.headers['content-disposition']) }
}

export function isAbort(error: unknown): boolean {
  return axios.isCancel(error)
}

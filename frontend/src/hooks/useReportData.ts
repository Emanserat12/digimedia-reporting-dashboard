import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { useDebouncedValue } from '@/hooks/useDebouncedValue'
import { ApiError, getDataset, getReport, isAbort, toParams } from '@/services/api'
import type { DatasetInfo, ReportQuery, ReportResponse, UploadResponse } from '@/types/report'

interface ReportRequest {
  key: string
  datasetId: string
  query: ReportQuery
}

function requestKey(datasetId: string, query: ReportQuery): string {
  return `${datasetId}|${JSON.stringify(toParams(query))}`
}

function asApiError(error: unknown): ApiError {
  return error instanceof ApiError ? error : new ApiError(0, 'Something went wrong while loading the report.')
}

/**
 * Loads the dataset description and the report for the current URL state.
 * Query changes are debounced, in-flight requests are aborted when superseded,
 * and the previous report stays on screen while the next one loads.
 */
export function useReportData(datasetId: string | null, query: ReportQuery) {
  const [dataset, setDataset] = useState<DatasetInfo | null>(null)
  const [report, setReport] = useState<ReportResponse | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [inFlight, setInFlight] = useState(false)
  const loadedKey = useRef<string | null>(null)
  const [loadedKeyState, setLoadedKeyState] = useState<string | null>(null)

  const key = datasetId ? requestKey(datasetId, query) : null
  // The key fully describes the request, so it is the only memo dependency.
  const request = useMemo<ReportRequest | null>(
    () => (datasetId && key ? { key, datasetId, query } : null),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [key],
  )
  const debounced = useDebouncedValue(request)

  const markLoaded = useCallback((loaded: string | null) => {
    loadedKey.current = loaded
    setLoadedKeyState(loaded)
  }, [])

  useEffect(() => {
    if (!datasetId) {
      setDataset(null)
      setReport(null)
      setError(null)
      markLoaded(null)
      return
    }
    if (dataset?.dataset_id === datasetId) return
    const controller = new AbortController()
    getDataset(datasetId, controller.signal)
      .then((info) => setDataset(info))
      .catch((err: unknown) => {
        if (!isAbort(err)) setError(asApiError(err))
      })
    return () => controller.abort()
    // Re-fetch only when the dataset id changes, not when the description arrives.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetId])

  useEffect(() => {
    if (!debounced || debounced.key === loadedKey.current) return
    const controller = new AbortController()
    setInFlight(true)
    getReport(debounced.datasetId, debounced.query, controller.signal)
      .then((next) => {
        setReport(next)
        setError(null)
        markLoaded(debounced.key)
      })
      .catch((err: unknown) => {
        if (!isAbort(err)) setError(asApiError(err))
      })
      .finally(() => {
        if (!controller.signal.aborted) setInFlight(false)
      })
    return () => controller.abort()
  }, [debounced, markLoaded])

  /** Adopt an upload response so the first view renders without a second request. */
  const seed = useCallback(
    (upload: UploadResponse, seededQuery: ReportQuery) => {
      setDataset(upload.dataset)
      setReport(upload.report)
      setError(null)
      markLoaded(requestKey(upload.dataset.dataset_id, seededQuery))
    },
    [markLoaded],
  )

  const isFetching = inFlight || (key !== null && key !== loadedKeyState && error === null)
  const matchesDataset = (value: { dataset_id: string } | null) => value !== null && value.dataset_id === datasetId

  return {
    dataset: matchesDataset(dataset) ? dataset : null,
    report: matchesDataset(report) ? report : null,
    error,
    isFetching,
    seed,
  }
}

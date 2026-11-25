"""v1 reporting API: upload ingest, in-memory aggregation and filtering."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from starlette.concurrency import run_in_threadpool

from app.api.v1.schemas import DatasetInfo, ReportQuery, ReportResponse, UploadResponse
from app.core.dataset_store import DatasetStore, StoredDataset
from app.core.security import UploadRejected, UploadTooLarge, client_key, read_single_file_upload
from app.transformers.aggregator import QueryError, build_report, describe_dataset
from app.transformers.normalizer import NormalizationError, normalize_export

router = APIRouter(prefix="/api/v1/reporting", tags=["reporting"])


def rate_limit(name: str) -> Callable[[Request], None]:
    def dependency(request: Request) -> None:
        limiter = request.app.state.rate_limiters[name]
        retry_after = limiter.hit(client_key(request))
        if retry_after is not None:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please slow down.",
                headers={"Retry-After": str(max(1, math.ceil(retry_after)))},
            )

    return dependency


def _store(request: Request) -> DatasetStore:
    return request.app.state.datasets


def _require_dataset(dataset_id: UUID, store: DatasetStore) -> StoredDataset:
    entry = store.get(dataset_id)
    if entry is None:
        raise HTTPException(status.HTTP_410_GONE, detail="This dataset has expired or does not exist. Upload the export again.")
    return entry


@router.post(
    "/upload",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("upload"))],
)
async def upload_export(
    request: Request,
    query: Annotated[ReportQuery, Query()],
    store: Annotated[DatasetStore, Depends(_store)],
) -> UploadResponse:
    """Accept one Meta export as multipart field ``file``; return the dataset and its first report view."""
    settings = request.app.state.settings
    try:
        filename, payload = await read_single_file_upload(request, settings)
        report = await run_in_threadpool(normalize_export, payload, filename, settings=settings)
    except UploadTooLarge as exc:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc)) from exc
    except UploadRejected as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except NormalizationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    dataset_id = uuid4()
    try:
        # Validate the query against the data before storing, so a rejected request leaves nothing behind.
        first_view = build_report(dataset_id, report, query)
    except QueryError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    entry = store.put(dataset_id, report, owner=client_key(request))
    return UploadResponse(dataset=describe_dataset(dataset_id, report, entry.expires_at), report=first_view)


@router.get("/datasets/{dataset_id}", dependencies=[Depends(rate_limit("query"))])
def get_dataset(dataset_id: UUID, store: Annotated[DatasetStore, Depends(_store)]) -> DatasetInfo:
    entry = _require_dataset(dataset_id, store)
    return describe_dataset(dataset_id, entry.report, entry.expires_at)


def _report(dataset_id: UUID, query: ReportQuery, store: DatasetStore) -> ReportResponse:
    entry = _require_dataset(dataset_id, store)
    try:
        return build_report(dataset_id, entry.report, query)
    except QueryError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc


@router.post("/datasets/{dataset_id}/report", dependencies=[Depends(rate_limit("query"))])
def post_report(
    dataset_id: UUID,
    query: ReportQuery,
    store: Annotated[DatasetStore, Depends(_store)],
) -> ReportResponse:
    """The report for a query sent as a JSON body. The dashboard uses this form: request URLs end up
    in hosting access logs, and filters carry client data such as campaign names."""
    return _report(dataset_id, query, store)


@router.get("/datasets/{dataset_id}/report", dependencies=[Depends(rate_limit("query"))])
def get_report(
    dataset_id: UUID,
    query: Annotated[ReportQuery, Query()],
    store: Annotated[DatasetStore, Depends(_store)],
) -> ReportResponse:
    """The same report with the query in the URL, for scripts and quick checks."""
    return _report(dataset_id, query, store)

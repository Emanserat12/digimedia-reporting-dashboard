"""In-memory filtering and aggregation over a normalized report (MANIFESTO §4).

* A1 — a view uses rows of exactly one breakdown level. A campaign that has no rows at that
  level is rolled up from its nearest finer level (additive metrics summed, never mixed with
  a level that already contains them).
* A2 — reach is never summed; it comes from the account totals row or a single matching row.
* A3 — CTR / CPC / frequency / cost per result are recomputed from summed bases, never averaged.
* A4 — results aggregate per ``result_type``; across types only within a family that counts one
  unit (purchases, leads, ...), and only when every type in it is additive.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import numpy as np
import pandas as pd

from app.api.v1.schemas import (
    BreakdownTotal,
    DatasetInfo,
    DimensionOut,
    FamilyTotal,
    MetricOut,
    Metrics,
    ReportQuery,
    ReportResponse,
    ResultTotal,
    ResultTypeOut,
    SortOrder,
    TimePoint,
)
from app.transformers.normalizer import (
    ALL,
    ATTRIBUTE_KEYS,
    DIM_PREFIX,
    EXTRA_PREFIX,
    LEVEL_COLUMN,
    PLATFORM_COLUMN,
    PURCHASE_ROAS,
    NormalizedReport,
    contract_row,
    cost_multiplier,
    level_key,
    round2,
    safe_div,
    safe_ratio,
)
from app.transformers.result_types import SUMMABLE_FAMILIES

_IDENTITY = ["campaign_name", *ATTRIBUTE_KEYS, "reporting_start", "reporting_end"]
_SUMMED = ["impressions", "amount_spent", "clicks", "link_clicks"]


class QueryError(ValueError):
    """The query is valid in shape but does not fit this dataset. Safe to return to the client."""


# --------------------------------------------------------------------------- dataset description

def describe_dataset(dataset_id: UUID, report: NormalizedReport, expires_at: float) -> DatasetInfo:
    frame = report.frame
    typed = frame.loc[frame["result_family"] != "none", ["result_type", "result_family", "cost_basis", "result_additive"]]
    result_types = [
        ResultTypeOut(result_type=t, family=f, cost_basis=b, additive=bool(a))
        for t, f, b, a in typed.drop_duplicates("result_type").sort_values("result_type").itertuples(index=False)
    ]
    accounts = sorted({a for a in frame["account_name"] if a})
    return DatasetInfo(
        dataset_id=dataset_id,
        account_name=report.account_name or (accounts[0] if len(accounts) == 1 else None),
        expires_at=datetime.fromtimestamp(expires_at, tz=UTC),
        source_sheet=report.source_sheet,
        currency=report.currency,
        clicks_source=report.clicks_source,
        has_link_clicks=report.has_link_clicks,
        row_count=len(report.frame),
        campaigns=sorted(frame["campaign_name"].unique()),
        objectives=sorted({o for o in frame["objective"] if o}),
        platforms=sorted(set(frame[PLATFORM_COLUMN]) - {ALL}),
        dimensions=[DimensionOut(key=d.key, label=d.label, values=d.values) for d in report.dimensions],
        breakdowns=[d.key for d in report.dimensions],
        result_types=result_types,
        families=sorted({r.family for r in result_types}),
        extra_metrics=[MetricOut(key=m.key, label=m.label, kind=m.kind) for m in report.extra_metrics],
        reporting_start=frame["reporting_start"].min(),
        reporting_end=frame["reporting_end"].max(),
        account_total=report.account_total,
        warnings=report.warnings,
    )


# --------------------------------------------------------------------------- report

def build_report(dataset_id: UUID, report: NormalizedReport, query: ReportQuery) -> ReportResponse:
    frame = report.frame
    filters = query.filters()
    _validate(report, query, filters)

    dim_columns = [c for c in frame.columns if c.startswith(DIM_PREFIX)]
    breakdown_columns = [f"{DIM_PREFIX}{key}" for key in query.breakdown]
    level = {*breakdown_columns, *(f"{DIM_PREFIX}{key}" for key in filters)}
    view = _rows_at_level(frame, frozenset(level), dim_columns)

    mask = pd.Series(True, index=view.index)
    for key, values in filters.items():
        mask &= view[f"{DIM_PREFIX}{key}"].isin(values)
    if query.campaign:
        mask &= view["campaign_name"].isin(query.campaign)
    if query.objective:
        mask &= view["objective"].isin(query.objective)
    if query.family:
        mask &= view["result_family"].isin(query.family)
    if query.since:
        mask &= view["reporting_start"] >= query.since.isoformat()
    if query.until:
        mask &= view["reporting_end"] <= query.until.isoformat()
    view = view.loc[mask]

    # A filter on a dimension that is not a breakdown narrows the rows, then is rolled away.
    hidden = [f"{DIM_PREFIX}{key}" for key in filters if key not in query.breakdown]
    if hidden and not view.empty:
        view = _rollup(view, breakdown_columns, dim_columns)

    view = view.sort_values(
        [query.sort.value, "campaign_name", *breakdown_columns],
        ascending=[query.order is SortOrder.asc, True, *([True] * len(breakdown_columns))],
        kind="stable",
        na_position="last",
    ).reset_index(drop=True)

    extra_keys = [m.key for m in report.extra_metrics]
    dimension_keys = [c.removeprefix(DIM_PREFIX) for c in dim_columns]
    covers_account = (
        report.account_total is not None
        and not (query.breakdown or filters or query.campaign or query.objective or query.family)
        and (query.since is None or query.since.isoformat() <= frame["reporting_start"].min())
        and (query.until is None or query.until.isoformat() >= frame["reporting_end"].max())
        and not view["aggregated"].any()
    )
    summary = _metrics(view, report, report.account_total.reach if covers_account and report.account_total else None)

    breakdown_totals: list[BreakdownTotal] = []
    if breakdown_columns and not view.empty:
        for values, group in view.groupby(breakdown_columns, sort=True):
            labels = values if isinstance(values, tuple) else (values,)
            breakdown_totals.append(
                BreakdownTotal(
                    values={k: str(v) for k, v in zip(query.breakdown, labels, strict=True)},
                    label=" · ".join(str(v) for v in labels),
                    metrics=_metrics(group, report, None),
                )
            )
        breakdown_totals.sort(key=lambda total: total.metrics.amount_spent, reverse=True)

    timeseries = [
        TimePoint(start=start, end=end, **_additive(group, report))
        for (start, end), group in view.groupby(["reporting_start", "reporting_end"], sort=True)
    ]
    daily = bool(timeseries) and all(point.start == point.end for point in timeseries)

    return ReportResponse(
        dataset_id=dataset_id,
        query=query,
        currency=report.currency,
        rows=[contract_row(record, dimension_keys, extra_keys) for record in view.to_dict("records")],
        summary=summary,
        breakdown_totals=breakdown_totals,
        timeseries=timeseries,
        granularity="daily" if daily else "period",
    )


def _validate(report: NormalizedReport, query: ReportQuery, filters: dict[str, set[str]]) -> None:
    dimensions = {d.key: d for d in report.dimensions}
    frame = report.frame
    for key in query.breakdown:
        if key not in dimensions:
            available = ", ".join(dimensions) or "none"
            raise QueryError(f"This export has no '{key}' breakdown. Available: {available}.")
    for key, values in filters.items():
        if key not in dimensions:
            raise QueryError(f"This export has no '{key}' dimension to filter on.")
        unknown = sorted(values - set(dimensions[key].values))
        if unknown:
            raise QueryError(f"Unknown {dimensions[key].label.lower()} value(s): {', '.join(unknown[:5])}.")
    unknown_campaigns = sorted(set(query.campaign) - set(frame["campaign_name"]))
    if unknown_campaigns:
        raise QueryError(f"Unknown campaign(s): {', '.join(unknown_campaigns[:5])}.")
    unknown_objectives = sorted(set(query.objective) - {o for o in frame["objective"] if o})
    if unknown_objectives:
        raise QueryError(f"Unknown objective(s): {', '.join(unknown_objectives[:5])}.")


# --------------------------------------------------------------------------- levels and roll-ups

def _rows_at_level(frame: pd.DataFrame, target: frozenset[str], dim_columns: list[str]) -> pd.DataFrame:
    """Rows whose specific (non-"all") dimensions are exactly ``target``.

    A campaign with no such rows (a flat export with no total rows, or a level Meta did not
    export) is rolled up from its smallest finer level that contains every target dimension.

    Levels come from the column the normalizer computed once at upload; a dataset holds only a
    handful of distinct levels, so the set logic runs per level, never per row.
    """
    level = frame[LEVEL_COLUMN]
    exact = frame.loc[level == level_key(target)]

    members = {key: frozenset(key.split("|")) if key else frozenset() for key in level.unique()}
    finer = sorted((key for key, columns in members.items() if target < columns), key=lambda key: (len(members[key]), key))
    if not finer:
        return exact
    candidates = frame.loc[level.isin(finer)]

    # Identities already present at the target level are not rolled up again; the rest take
    # their smallest finer level (rank 0 = fewest extra dimensions).
    identity = _identity_frame(candidates)
    covered = pd.MultiIndex.from_frame(identity).isin(pd.MultiIndex.from_frame(_identity_frame(exact)))
    rank = candidates[LEVEL_COLUMN].map({key: order for order, key in enumerate(finer)})
    smallest = rank.groupby([identity[column] for column in _IDENTITY], sort=False).transform("min")
    chosen = candidates.loc[~covered & (rank == smallest)]
    if chosen.empty:
        return exact
    return pd.concat([exact, _rollup(chosen, sorted(target), dim_columns)], ignore_index=True)


_MISSING = "\x00missing"


def _identity_frame(rows: pd.DataFrame) -> pd.DataFrame:
    """Identity columns with missing attributes made comparable (None and NaN never equal)."""
    return rows[_IDENTITY].astype(object).where(rows[_IDENTITY].notna(), _MISSING)


def _rollup(rows: pd.DataFrame, keep: list[str], dim_columns: list[str]) -> pd.DataFrame:
    """Sum rows across every dimension not in ``keep``, in one vectorised groupby.

    A group of one row keeps that row as it is (reach included: it still describes exactly one
    source row). A group of several rows sums the additive metrics, sets reach and frequency to
    null (unique people do not add up), and recomputes every ratio from the sums. Results follow
    MANIFESTO A4: one type is summed when additive; several types are summed only inside a family
    that counts one unit; anything else is null.
    """
    if rows.empty:
        return rows
    keys = [*_IDENTITY, *keep]
    summed = [*_SUMMED, *(c for c in rows.columns if c.startswith(EXTRA_PREFIX))]
    typed = rows["result_family"] != "none"
    helpers = pd.DataFrame(
        {
            "_typed": typed.astype(int),
            "_type": rows["result_type"].where(typed),
            "_family": rows["result_family"].where(typed),
            "_additive": rows["result_additive"].astype(float).where(typed),
            "_basis": rows["cost_basis"].where(typed),
            "_results": rows["results"].where(typed),
        },
        index=rows.index,
    )
    grouped = pd.concat([rows, helpers], axis=1).groupby(keys, sort=False, dropna=False)

    out = grouped.first()  # one-row groups: exactly the source row
    size = grouped.size()
    multi = size > 1
    if multi.any():
        sums = grouped[summed].sum(min_count=1)
        typed_count = grouped["_typed"].sum()
        type_count = grouped["_type"].nunique()
        family_count = grouped["_family"].nunique()
        all_additive = grouped["_additive"].min() == 1
        typed_total = grouped["_results"].sum()

        one_type = type_count == 1
        additive_one = out["_additive"] == 1
        single_family = out["_family"].where(family_count == 1, "none")
        summable = single_family.isin(list(SUMMABLE_FAMILIES)) & all_additive

        result_type = np.where(type_count == 0, "", np.where(one_type, out["_type"], "mixed"))
        family = np.where(type_count == 0, "none", np.where(one_type, out["_family"], single_family))
        additive = np.where(type_count == 0, True, np.where(one_type, additive_one, summable))
        basis = np.where(one_type, out["_basis"], "result")
        results = np.where(
            type_count == 0,
            0.0,
            np.where(
                one_type,
                np.where(additive_one, typed_total, np.where(typed_count == 1, out["_results"], np.nan)),
                np.where(summable, typed_total, np.nan),
            ),
        )

        for column in summed:
            out[column] = out[column].where(~multi, sums[column])
        for column, values in (
            ("result_type", result_type), ("result_family", family), ("result_additive", additive),
            ("cost_basis", basis), ("results", results),
        ):
            out[column] = pd.Series(values, index=out.index).where(multi, out[column])
        out["reach"] = out["reach"].where(~multi, np.nan)
        out["frequency"] = out["frequency"].where(~multi, np.nan)
        out["aggregated"] = out["aggregated"].where(~multi, True)

        spend = out["amount_spent"]
        has_link = out["link_clicks"].notna()
        recomputed = {
            "ctr": safe_div(out["clicks"], out["impressions"]) * 100,
            "cpc": safe_div(spend, out["clicks"]),
            "link_ctr": (safe_div(out["link_clicks"], out["impressions"]) * 100).where(has_link, out["link_ctr"]),
            "link_cpc": safe_div(spend, out["link_clicks"]).where(has_link, out["link_cpc"]),
            "cost_per_result": (safe_div(spend, out["results"]) * out["cost_basis"].map(cost_multiplier)).where(
                out["results"].notna(), np.nan
            ),
        }
        roas_column = f"{EXTRA_PREFIX}{PURCHASE_ROAS.key}"
        if roas_column in out.columns:
            recomputed[roas_column] = safe_div(out[f"{EXTRA_PREFIX}purchase_value"], spend)
        for column, values in recomputed.items():
            out[column] = values.where(multi, out[column])

    rolled = out.reset_index()
    for column in dim_columns:
        if column not in keep:
            rolled[column] = ALL
    rolled[LEVEL_COLUMN] = level_key(keep)
    for column in ATTRIBUTE_KEYS:  # grouping turns a missing attribute into NaN; the contract wants None
        rolled[column] = rolled[column].astype(object).where(rolled[column].notna(), None)
    rolled = rolled[list(rows.columns)]
    return rolled.astype({c: t for c, t in rows.dtypes.items() if t != object})


# --------------------------------------------------------------------------- metrics

def _additive(rows: pd.DataFrame, report: NormalizedReport) -> dict[str, Any]:
    spend = float(rows["amount_spent"].sum())
    impressions = int(rows["impressions"].sum())
    clicks = int(rows["clicks"].sum()) if report.clicks_source != "unavailable" else None
    link_clicks = int(rows["link_clicks"].sum()) if report.has_link_clicks else None
    return {
        "amount_spent": round2(spend),
        "impressions": impressions,
        "clicks": clicks,
        "ctr": round2(safe_ratio(clicks or 0, impressions) * 100),
        "cpc": round2(safe_ratio(spend, clicks or 0)),
        "link_clicks": link_clicks,
    }


def _metrics(rows: pd.DataFrame, report: NormalizedReport, account_reach: int | None) -> Metrics:
    if account_reach is not None:
        reach, basis = account_reach, "account_total"
    elif len(rows) == 1 and not math.isnan(rows["reach"].iloc[0]):
        reach, basis = int(rows["reach"].iloc[0]), "single_row"
    else:
        reach, basis = None, "unavailable"

    additive = _additive(rows, report)
    spend = float(rows["amount_spent"].sum())
    link_clicks = additive["link_clicks"]

    typed = rows.loc[rows["result_family"] != "none"]
    results = [_result_total(result_type, group) for result_type, group in typed.groupby("result_type", sort=True)]
    families = [_family_total(family, group) for family, group in typed.groupby("result_family", sort=True)]
    families.sort(key=lambda total: total.amount_spent, reverse=True)

    extra: dict[str, float] = {}
    for metric in report.extra_metrics:
        if metric.kind != "ratio":
            extra[metric.key] = round2(rows[f"{EXTRA_PREFIX}{metric.key}"].sum())
    if "purchase_value" in extra:
        extra[PURCHASE_ROAS.key] = round2(safe_ratio(rows[f"{EXTRA_PREFIX}purchase_value"].sum(), spend))

    return Metrics(
        **{k: v for k, v in additive.items() if k != "link_clicks"},
        link_clicks=link_clicks,
        link_ctr=None if link_clicks is None else round2(safe_ratio(link_clicks, additive["impressions"]) * 100),
        link_cpc=None if link_clicks is None else round2(safe_ratio(spend, link_clicks)),
        reach=reach,
        frequency=None if reach is None else round2(safe_ratio(additive["impressions"], reach)),
        reach_basis=basis,
        results=results,
        families=families,
        primary_family=families[0].family if families else None,
        extra_metrics=extra,
    )


def _result_total(result_type: str, group: pd.DataFrame) -> ResultTotal:
    additive = bool(group["result_additive"].all())
    basis = group["cost_basis"].iloc[0]
    spend = float(group["amount_spent"].sum())
    if additive:
        value: float | None = float(group["results"].sum())
    elif len(group) == 1 and not math.isnan(group["results"].iloc[0]):
        value = float(group["results"].iloc[0])
    else:
        value = None
    return ResultTotal(
        result_type=result_type,
        family=group["result_family"].iloc[0],
        cost_basis=basis,
        additive=additive,
        results=None if value is None else round2(value),
        cost_per_result=None if value is None else round2(safe_ratio(spend, value) * cost_multiplier(basis)),
        amount_spent=round2(spend),
    )


def _family_total(family: str, group: pd.DataFrame) -> FamilyTotal:
    types = sorted(group["result_type"].unique())
    spend = float(group["amount_spent"].sum())
    if len(types) == 1:
        single = _result_total(types[0], group)
        return FamilyTotal(
            family=family, result_types=types, cost_basis=single.cost_basis,
            results=single.results, cost_per_result=single.cost_per_result, amount_spent=single.amount_spent,
        )
    summable = family in SUMMABLE_FAMILIES and bool(group["result_additive"].all()) and group["results"].notna().all()
    value = float(group["results"].sum()) if summable else None
    return FamilyTotal(
        family=family,
        result_types=types,
        cost_basis="result",
        results=None if value is None else round2(value),
        cost_per_result=None if value is None else round2(safe_ratio(spend, value)),
        amount_spent=round2(spend),
    )

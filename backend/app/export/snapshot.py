"""The report as a presentation model: what the PDF says, as finished strings.

Everything here mirrors a dashboard panel (named in each docstring). Figures come from
``build_report`` only; this module formats and arranges them. The one sum it makes is additive
spend (a campaign's rows, or the breakdown totals, for a bar's length and share), as the dashboard
does. Ratios (CTR, CPC, cost per result) are never summed or averaged here: they are read from
``build_report`` or left out (MANIFESTO §8, A3). The model is plain frozen dataclasses, so the template has no logic to get wrong
and tests can assert on it without a browser.

The export is always the **full account**: the default view with no filters, plus one view per
breakdown dimension the export contains.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal
from uuid import UUID

from app.api.v1.schemas import DatasetInfo, Metrics, ReportQuery, ReportResponse, TimePoint
from app.export.format import (
    DASH,
    Formatters,
    format_period,
    format_prepared,
    format_short_date,
)
from app.export.labels import (
    HIGHLIGHT,
    cost_basis_suffix,
    dimension_value_color,
    dimension_value_label,
    family_plural,
    family_singular,
    result_wording,
)
from app.transformers.aggregator import build_report, describe_dataset
from app.transformers.normalizer import NormalizedReport, UnifiedCampaignRow

CHART_WIDTH = 382
CHART_HEIGHT = 132
CHART_LEFT = 44  # room for the value labels on the left edge

REACH_HELP = "Reach counts unique people, so it cannot be added across rows. It is shown for the whole account or a single row."


# --------------------------------------------------------------------------- model


@dataclass(frozen=True)
class Figure:
    """One headline figure (dashboard: MetricGrid). The first is the lead."""

    label: str
    value: str
    foot: str


@dataclass(frozen=True)
class Bar:
    """A labelled value with a meter under it (dashboard: Mix / Efficiency / campaign comparison)."""

    name: str
    value: str
    fraction: float
    color: str
    share: str | None = None
    caption: str = ""
    swatch: bool = False


@dataclass(frozen=True)
class Cell:
    label: str
    value: str


@dataclass(frozen=True)
class Card:
    """One table row, set as a card with a two-column metric grid (dashboard: BreakdownTable)."""

    title: str
    subtitle: str
    cells: tuple[Cell, ...]
    tag: str | None = None
    tag_color: str | None = None
    is_total: bool = False


@dataclass(frozen=True)
class TrendChart:
    """An area chart already reduced to drawing numbers: the template only places them."""

    line: str
    area: str
    y_ticks: tuple[tuple[float, str], ...]
    x_ticks: tuple[tuple[float, str, str], ...]  # x, label, text-anchor
    last_x: float
    last_y: float


@dataclass(frozen=True)
class BarsBlock:
    title: str
    description: str
    bars: tuple[Bar, ...]
    empty: str = ""
    foot: str = ""
    kind: Literal["bars"] = "bars"


@dataclass(frozen=True)
class CardsBlock:
    title: str
    description: str
    cards: tuple[Card, ...]
    total: Card | None = None
    foot: str = ""
    kind: Literal["cards"] = "cards"


@dataclass(frozen=True)
class ChartBlock:
    title: str
    description: str
    chart: TrendChart | None
    empty: str = ""
    kind: Literal["chart"] = "chart"


Block = BarsBlock | CardsBlock | ChartBlock


@dataclass(frozen=True)
class Section:
    anchor: str
    nav_label: str
    title: str
    blocks: tuple[Block, ...]


@dataclass(frozen=True)
class Snapshot:
    title: str
    client: str
    period: str
    detail: str
    prepared: str
    figures: tuple[Figure, ...]
    sections: tuple[Section, ...]
    notes: tuple[str, ...]
    figure_note: str = ""
    frequency: float | None = None


# --------------------------------------------------------------------------- helpers


def _round_int(value: float) -> int:
    return int(Decimal(repr(float(value))).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _dash_if_none(value: float | None, render) -> str:
    return DASH if value is None else render(value)


def _distinct_campaigns(report: ReportResponse) -> int:
    return len({row.campaign_name for row in report.rows})


# --------------------------------------------------------------------------- key figures


def _figures(report: ReportResponse, dataset: DatasetInfo, fmt: Formatters) -> tuple[Figure, ...]:
    """Dashboard: MetricGrid. The outcome the client pays for leads; spend leads when there is none."""
    summary = report.summary
    primary = next((f for f in summary.families if f.family == summary.primary_family), None)
    others = [f for f in summary.families if f is not primary and f.results is not None][:2]
    use_link = summary.link_clicks is not None
    campaigns = _distinct_campaigns(report)
    family = primary.family if primary else None

    if primary is not None and primary.cost_basis == "thousand":
        cpr_label = "Cost per 1,000 reached"
    else:
        cpr_label = f"Cost per {family_singular(family)}" if family else "Cost per result"

    if others:
        cpr_foot = "Also " + " \u00b7 ".join(f"{fmt.integer(f.results or 0)} {family_plural(f.family).lower()}" for f in others)
    elif primary is not None and primary.results is not None:
        cpr_foot = f"{fmt.integer(_round_int(primary.results))} {family_plural(family).lower()} from {fmt.currency(summary.amount_spent)} spent"
    else:
        cpr_foot = "Spend \u00f7 results"

    cost_per_result = Figure(
        cpr_label,
        _dash_if_none(primary.cost_per_result if primary else None, fmt.currency),
        cpr_foot,
    )

    if use_link:
        clicks_label, clicks_value = "Link clicks", summary.link_clicks
        clicks_foot = f"CTR {fmt.percent(summary.link_ctr or 0)} \u00b7 CPC {fmt.currency(summary.link_cpc or 0)}"
    else:
        clicks_label, clicks_value = "Clicks (all)", summary.clicks
        clicks_foot = "No click data in this export" if summary.clicks is None else f"CTR {fmt.percent(summary.ctr)} \u00b7 CPC {fmt.currency(summary.cpc)}"

    currency_tail = f" \u00b7 {dataset.currency}" if dataset.currency else ""
    supporting = [
        Figure(
            "Amount spent",
            fmt.currency(summary.amount_spent),
            f"Across {fmt.integer(campaigns)} campaign{'' if campaigns == 1 else 's'}{currency_tail}",
        ),
        Figure(
            family_plural(family) if family else "Results",
            _dash_if_none(primary.results if primary else None, lambda v: fmt.integer(_round_int(v))),
            "No result type in this selection" if primary is None else "Meta result",
        ),
        Figure(clicks_label, _dash_if_none(clicks_value, lambda v: fmt.integer(_round_int(v))), clicks_foot),
        Figure(
            "Impressions",
            fmt.integer(summary.impressions),
            "Reach not additive here" if summary.reach is None else f"Reach {fmt.integer(summary.reach)} \u00b7 Frequency {fmt.decimal(summary.frequency or 0)}",
        ),
    ]
    # With no result in the selection there is no cost per result to lead with: spend leads instead.
    if cost_per_result.value == DASH:
        return (*supporting, cost_per_result)
    return (cost_per_result, *supporting)


# --------------------------------------------------------------------------- table rows as cards


def _cells(
    metrics: Metrics | UnifiedCampaignRow,
    dataset: DatasetInfo,
    summary: Metrics,
    fmt: Formatters,
    *,
    total: bool,
) -> tuple[Cell, ...]:
    """The dashboard table's columns (BreakdownTable.buildColumns), for a row or for the total line."""
    primary = next((f for f in summary.families if f.family == summary.primary_family), None)
    single_family = primary if len(summary.families) == 1 and primary else None

    if total:
        m: Metrics = metrics  # type: ignore[assignment]
        spend, impressions = fmt.currency(m.amount_spent), fmt.integer(m.impressions)
        reach = _dash_if_none(m.reach, fmt.integer)
        frequency = _dash_if_none(m.frequency, fmt.decimal)
        results = fmt.integer(single_family.results) if single_family and single_family.results is not None else DASH
        cpr = (
            f"{fmt.currency(single_family.cost_per_result)}{cost_basis_suffix(single_family.cost_basis)}"
            if single_family and single_family.cost_per_result is not None
            else DASH
        )
        ctr = DASH if m.clicks is None else fmt.percent(m.ctr)
        cpc = DASH if m.clicks is None else fmt.currency(m.cpc)
        link_clicks = _dash_if_none(m.link_clicks, fmt.integer)
        link_ctr = _dash_if_none(m.link_ctr, fmt.percent)
        extras = m.extra_metrics
    else:
        r: UnifiedCampaignRow = metrics  # type: ignore[assignment]
        spend, impressions = fmt.currency(r.amount_spent), fmt.integer(r.impressions)
        reach = _dash_if_none(r.reach, fmt.integer)
        frequency = _dash_if_none(r.frequency, fmt.decimal)
        has_result = r.result_family != "none" and r.results is not None
        results = fmt.integer(r.results) if has_result else DASH
        cpr = (
            f"{fmt.currency(r.cost_per_result)}{cost_basis_suffix(r.cost_basis)}"
            if r.result_family != "none" and r.cost_per_result is not None
            else DASH
        )
        ctr, cpc = fmt.percent(r.ctr), fmt.currency(r.cpc)
        link_clicks = _dash_if_none(r.link_clicks, fmt.integer)
        link_ctr = _dash_if_none(r.link_ctr, fmt.percent)
        extras = r.extra_metrics

    cells = [
        Cell("Spend", spend),
        Cell("Impressions", impressions),
        Cell("Reach", reach),
        Cell("Frequency", frequency),
        Cell("Results", results),
        Cell("Cost / result", cpr),
        Cell("CTR (all)", ctr),
        Cell("CPC (all)", cpc),
    ]
    if dataset.has_link_clicks:
        cells += [Cell("Link clicks", link_clicks), Cell("CTR (link)", link_ctr)]
    for metric in dataset.extra_metrics:
        value = extras.get(metric.key)
        if value is None:
            text = DASH
        elif metric.kind == "currency":
            text = fmt.currency(value)
        elif metric.kind == "ratio":
            text = f"{fmt.decimal(value)}\u00d7"
        else:
            text = fmt.integer(value)
        cells.append(Cell(metric.label, text))
    return tuple(cells)


def _row_subtitle(row: UnifiedCampaignRow, multi_period: bool) -> str:
    result = "No single result type" if row.result_family == "none" else result_wording(row.result_family, row.result_type)
    parts = [row.objective, result]
    if multi_period:
        parts.insert(0, format_period(row.reporting_start, row.reporting_end))
    return " \u00b7 ".join(p for p in parts if p)


def _cards(
    report: ReportResponse,
    dataset: DatasetInfo,
    fmt: Formatters,
    *,
    dimension_key: str | None,
    max_rows: int,
) -> tuple[tuple[Card, ...], Card | None, str]:
    """Dashboard: BreakdownTable. Every row, in the dashboard's order, capped at ``max_rows``."""
    multi_period = len(report.timeseries) > 1
    dimension = next((d for d in dataset.dimensions if d.key == dimension_key), None)
    shown = report.rows[:max_rows]
    cards: list[Card] = []
    for row in shown:
        tag = tag_color = None
        if dimension is not None:
            value = row.platform if dimension.key == "publisher_platform" else row.dimensions.get(dimension.key, "all")
            tag = dimension_value_label(dimension.key, value)
            tag_color = dimension_value_color(dimension.key, dimension.values, value)
        title = row.campaign_name + (" *" if row.aggregated else "")
        cards.append(Card(title, _row_subtitle(row, multi_period), _cells(row, dataset, report.summary, fmt, total=False), tag, tag_color))

    total = None
    if len(report.rows) > 1:
        total = Card("Total", f"All {fmt.integer(len(report.rows))} rows", _cells(report.summary, dataset, report.summary, fmt, total=True), is_total=True)

    notes: list[str] = []
    if len(report.rows) > len(shown):
        notes.append(f"Showing the {fmt.integer(len(shown))} highest-spend rows of {fmt.integer(len(report.rows))}; the dashboard lists every row. The total line covers all of them.")
    if any(row.aggregated for row in report.rows):
        notes.append("Rows marked * are added up from finer rows, so their reach is not shown.")
    return tuple(cards), total, " ".join(notes)


def _table_description(report: ReportResponse) -> str:
    families = [family_plural(f.family).lower() for f in report.summary.families]
    parts = [f"{len(report.rows)} row{'' if len(report.rows) == 1 else 's'}"]
    if len(families) > 1:
        parts.append(f"results include {', '.join(families)}")
    return " \u00b7 ".join(parts)


# --------------------------------------------------------------------------- bar lists


def _more_note(total: int, shown: int) -> str:
    """The visible notice when a bar list is cut to the row limit (the figures above it are not)."""
    return f"Showing the {shown} highest of {total}; the dashboard lists all." if total > shown else ""


def _campaign_spend_bars(report: ReportResponse, fmt: Formatters, limit: int) -> tuple[tuple[Bar, ...], str]:
    """Dashboard: the campaign comparison, ranked by spend. Each campaign is its rows added up."""
    totals: dict[str, float] = {}
    for row in report.rows:
        totals[row.campaign_name] = totals.get(row.campaign_name, 0.0) + row.amount_spent
    ranked = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    top = ranked[0][1] if ranked else 0.0
    spent = sum(totals.values())
    bars = tuple(
        Bar(
            name,
            fmt.currency(value),
            value / top if top > 0 else 0.0,
            HIGHLIGHT,
            caption=f"{fmt.decimal(value / spent * 100) if spent > 0 else fmt.decimal(0)}% of spend",
        )
        for name, value in ranked[:limit]
    )
    return bars, _more_note(len(ranked), len(bars))


def _efficiency(report: ReportResponse, fmt: Formatters, limit: int) -> BarsBlock:
    """Dashboard: BreakdownList.Efficiency, cost per result by campaign, lowest first."""
    primary = report.summary.primary_family
    noun = family_singular(primary) if primary else "result"
    multi_period = len(report.timeseries) > 1
    converting = sorted(
        (r for r in report.rows if r.result_family == primary and r.results is not None and r.results > 0 and r.cost_per_result is not None),
        key=lambda r: r.cost_per_result or 0,
    )
    worst = max((r.cost_per_result or 0 for r in converting), default=0.0)
    bars = tuple(
        Bar(
            row.campaign_name,
            f"{fmt.currency(row.cost_per_result or 0)}{cost_basis_suffix(row.cost_basis)}",
            (row.cost_per_result or 0) / worst if worst > 0 else 0.0,
            HIGHLIGHT,
            caption=(f"{format_period(row.reporting_start, row.reporting_end)} \u00b7 " if multi_period else "")
            + f"{fmt.integer(row.results or 0)} {result_wording(row.result_family, row.result_type).lower()} \u00b7 {fmt.currency(row.amount_spent)} spent",
        )
        for row in converting[:limit]
    )
    other = len(report.rows) - len(converting)
    unit = family_plural(primary).lower() if primary else "results"
    foot = f"{other} other {'row' if other == 1 else 'rows'} recorded no {unit}; see the table." if other > 0 else ""
    foot = " ".join(part for part in (foot, _more_note(len(converting), len(bars))) if part)
    description = f"Lowest first{f', {unit} only' if primary else ''}{', by campaign and period' if multi_period else ', by campaign'}"
    return BarsBlock(f"Cost per {noun}", description, bars, empty="No rows recorded results in this selection.", foot=foot)


def _mix(report: ReportResponse, dataset: DatasetInfo, fmt: Formatters, limit: int) -> BarsBlock:
    """Dashboard: BreakdownList.Mix, the share of spend across one breakdown's values."""
    key = report.query.breakdown[0]
    dimension = next((d for d in dataset.dimensions if d.key == key), None)
    totals = report.breakdown_totals
    spend = sum(t.metrics.amount_spent for t in totals)
    bars = []
    for total in totals[:limit]:  # already sorted by spend; shares use the full spend
        value = total.values.get(key, total.label)
        color = dimension_value_color(key, dimension.values, value) if dimension else None
        share = total.metrics.amount_spent / spend if spend > 0 else 0.0
        family = total.metrics.families[0] if total.metrics.families else None
        ctr = DASH if total.metrics.clicks is None else fmt.percent(total.metrics.ctr)
        if family is not None and family.results is not None:
            noun = family_singular(family.family) if family.results == 1 else family_plural(family.family).lower()
            each = f" \u00b7 {fmt.currency(family.cost_per_result)}{cost_basis_suffix(family.cost_basis)} each" if family.cost_per_result is not None else ""
            outcome = f"{fmt.integer(family.results)} {noun}{each}"
        else:
            outcome = "No results"
        bars.append(
            Bar(
                dimension_value_label(key, value),
                fmt.currency(total.metrics.amount_spent),
                share,
                color or HIGHLIGHT,
                share=f"{fmt.decimal(share * 100)}%",
                caption=f"CTR {ctr} \u00b7 {outcome}",
                swatch=color is not None,
            )
        )
    label = (dimension.label if dimension else key).lower()
    return BarsBlock(f"Mix by {label}", "Share of spend across the selected rows", tuple(bars), empty="No rows in this selection.", foot=_more_note(len(totals), len(bars)))


# --------------------------------------------------------------------------- trend


def _trend_chart(points: list[TimePoint], value, axis_label) -> TrendChart:
    """An area chart of one metric over the reporting periods, as drawing coordinates."""
    values = [value(p) for p in points]
    top = max(values) if max(values) > 0 else 1.0
    width = CHART_WIDTH - CHART_LEFT
    count = len(points)

    def x(index: int) -> float:
        return CHART_LEFT + (width * index / (count - 1) if count > 1 else 0)

    def y(v: float) -> float:
        return round(CHART_HEIGHT - 20 - (CHART_HEIGHT - 32) * v / top, 1)

    coords = [(round(x(i), 1), y(v)) for i, v in enumerate(values)]
    line = "M" + " L".join(f"{cx},{cy}" for cx, cy in coords)
    floor = CHART_HEIGHT - 20
    area = f"{line} L{coords[-1][0]},{floor} L{coords[0][0]},{floor} Z"
    ticks = ((y(0.0), axis_label(0.0)), (y(top / 2), axis_label(top / 2)), (y(top), axis_label(top)))
    first, last = points[0], points[-1]
    x_ticks = ((CHART_LEFT, format_short_date(first.start), "start"), (CHART_WIDTH, format_short_date(last.start), "end"))
    return TrendChart(line, area, ticks, x_ticks, coords[-1][0], coords[-1][1])


def _trend_blocks(report: ReportResponse, fmt: Formatters) -> tuple[ChartBlock, ...]:
    """Dashboard: PerformanceChart.TrendChart, with its four metrics shown one under another."""
    points = report.timeseries
    scope = "Daily" if report.granularity == "daily" else "Per reporting period"
    description = f"{scope} totals, whole account"
    blocks = [
        ChartBlock("Spend", description, _trend_chart(points, lambda p: p.amount_spent, fmt.currency_compact)),
        ChartBlock("Impressions", description, _trend_chart(points, lambda p: float(p.impressions), fmt.compact)),
    ]
    if any(p.clicks is None for p in points):
        blocks.append(ChartBlock("Clicks", description, None, empty="This export has no click data."))
    else:
        blocks.append(ChartBlock("Clicks", description, _trend_chart(points, lambda p: float(p.clicks or 0), fmt.compact)))
    blocks.append(ChartBlock("CTR", description, _trend_chart(points, lambda p: p.ctr, lambda v: f"{fmt.decimal(v)}%")))
    return tuple(blocks)


# --------------------------------------------------------------------------- notes


def data_notes(dataset: DatasetInfo) -> list[str]:
    """Dashboard: DataNotes. The same findings, in the same order."""
    notes = list(dataset.warnings)
    if dataset.clicks_source == "derived_from_cpc_all" and not dataset.has_link_clicks:
        notes.insert(0, "Clicks are all clicks, worked out as amount spent \u00f7 CPC (all). Add the Link clicks column to the export for link CTR.")
    if not dataset.breakdowns:
        notes.append("No breakdown columns in this export. Add Platform, Age or Placement in Ads Manager to compare segments.")
    return notes


# --------------------------------------------------------------------------- entry point


def build_snapshot(
    dataset_id: UUID,
    stored: NormalizedReport,
    *,
    expires_at: float = 0.0,
    prepared: date | None = None,
    max_rows: int = 400,
) -> Snapshot:
    """The whole account: the default view plus one view per breakdown dimension in the export."""
    dataset = describe_dataset(dataset_id, stored, expires_at)
    fmt = Formatters(dataset.currency)
    overview = build_report(dataset_id, stored, ReportQuery())
    client = dataset.account_name or "Meta Ads account"

    sections: list[Section] = []
    if overview.rows:
        spend_bars = _campaign_spend_bars(overview, fmt, max_rows)
        sections.append(
            Section(
                "campaigns",
                "Campaigns",
                "Campaigns",
                (
                    BarsBlock("Spend by campaign", f"{format_period(dataset.reporting_start, dataset.reporting_end)} \u00b7 ranked by spend", spend_bars[0], foot=spend_bars[1]),
                    _efficiency(overview, fmt, max_rows),
                    _campaign_table(overview, dataset, fmt, max_rows),
                ),
            )
        )
        if len(overview.timeseries) > 1:
            sections.insert(0, Section("trend", "Trend", "Performance trend", _trend_blocks(overview, fmt)))
        for key in dataset.breakdowns:
            view = build_report(dataset_id, stored, ReportQuery(breakdown=[key]))
            label = next((d.label for d in dataset.dimensions if d.key == key), key)
            cards, total, foot = _cards(view, dataset, fmt, dimension_key=key, max_rows=max_rows)
            sections.append(
                Section(
                    f"by-{key}".replace("_", "-"),
                    label,
                    f"By {label.lower()}",
                    (
                        _mix(view, dataset, fmt, max_rows),
                        CardsBlock(f"Campaigns by {label.lower()}", _table_description(view), cards, total, foot),
                    ),
                )
            )

    notes = data_notes(dataset)
    return Snapshot(
        title=f"{client} \u00b7 Meta Ads performance report",
        client=client,
        period=format_period(dataset.reporting_start, dataset.reporting_end),
        detail=f"{len(dataset.campaigns)} campaign{'' if len(dataset.campaigns) == 1 else 's'} \u00b7 {dataset.currency or 'currency not stated'}",
        prepared=format_prepared(prepared or date.today()),
        figures=_figures(overview, dataset, fmt) if overview.rows else (),
        figure_note=REACH_HELP if overview.rows and overview.summary.reach is None else "",
        frequency=overview.summary.frequency,
        sections=tuple(sections),
        notes=tuple(notes),
    )


def _campaign_table(report: ReportResponse, dataset: DatasetInfo, fmt: Formatters, max_rows: int) -> CardsBlock:
    cards, total, foot = _cards(report, dataset, fmt, dimension_key=None, max_rows=max_rows)
    return CardsBlock("All campaigns", _table_description(report), cards, total, foot)

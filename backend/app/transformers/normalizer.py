"""Meta Ads export normalization pipeline (Protocol v1).

Turns an Ads Manager export (.xlsx or .csv) into ``UnifiedCampaignRow`` records
(data_schema.md §2). Rules are fixed in .spec_vault/MANIFESTO.md §1–§3:

* metadata rows above the header and the account totals row are stripped;
* every breakdown column Meta can export (platform, age, gender, placement, ad set, ad, ...)
  is kept as a dimension; unknown text columns become generic dimensions, never dropped;
* nested breakdown rows (blank ``Campaign name``) are forward-filled onto their parent;
* clicks come from a ``Clicks (all)`` column, or are derived as ``spend / CPC (all)``;
* each ``Result type`` is classified into a family with its additivity and cost basis;
* every ratio goes through ``safe_div`` and is rounded half-up to 2 places at the edge.

Everything runs on in-memory buffers; nothing touches the disk.
"""

from __future__ import annotations

import csv
import io
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal, get_args
from warnings import catch_warnings, filterwarnings

import numpy as np
import openpyxl
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings, get_settings
from app.core.security import UploadKind, assert_safe_xlsx, sanitize_cell_text, sniff_upload
from app.transformers.result_types import CostBasis, ResultFamily, classify_result_type

Platform = Literal["all", "instagram", "facebook", "threads", "audience_network", "whatsapp", "unknown"]
PLATFORMS: frozenset[str] = frozenset(get_args(Platform))

ISO_DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
ALL = "all"


class UnifiedCampaignRow(BaseModel):
    """Wire contract from data_schema.md §2. No extra fields, ever."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    campaign_name: str = Field(min_length=1)
    objective: str | None
    platform: Platform
    # Breakdown values other than platform, e.g. {"age": "25-34"}. Absent key = all values.
    dimensions: dict[str, str]
    # Reach and frequency are null on rows rolled up from finer rows: unique people do not add up.
    reach: int | None = Field(ge=0)
    impressions: int = Field(ge=0)
    frequency: float | None = Field(ge=0)
    amount_spent: float = Field(ge=0)
    result_type: str
    result_family: ResultFamily
    cost_basis: CostBasis
    results: float | None = Field(ge=0)
    cost_per_result: float | None = Field(ge=0)
    ctr: float = Field(ge=0)
    cpc: float = Field(ge=0)
    link_clicks: int | None = Field(ge=0)
    link_ctr: float | None = Field(ge=0)
    link_cpc: float | None = Field(ge=0)
    extra_metrics: dict[str, float]
    reporting_start: str = Field(pattern=ISO_DATE_PATTERN)
    reporting_end: str = Field(pattern=ISO_DATE_PATTERN)
    aggregated: bool


class AccountTotal(BaseModel):
    """The export's account totals row: the only source of de-duplicated account reach."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reach: int = Field(ge=0)
    impressions: int = Field(ge=0)
    frequency: float = Field(ge=0)
    amount_spent: float = Field(ge=0)
    clicks: int | None = Field(default=None, ge=0)
    ctr: float = Field(ge=0)
    cpc: float = Field(ge=0)
    result_type: str
    reporting_start: str = Field(pattern=ISO_DATE_PATTERN)
    reporting_end: str = Field(pattern=ISO_DATE_PATTERN)


ClicksSource = Literal["column", "derived_from_cpc_all", "unavailable"]
MetricKind = Literal["count", "currency", "ratio"]


@dataclass(frozen=True)
class DimensionInfo:
    key: str
    label: str
    values: list[str]


@dataclass(frozen=True)
class MetricInfo:
    key: str
    label: str
    kind: MetricKind


@dataclass(frozen=True)
class NormalizedReport:
    # Full-precision frame for the aggregation layer; never serialized as-is. It is the only
    # copy of the rows a stored dataset keeps.
    frame: pd.DataFrame
    account_total: AccountTotal | None
    currency: str | None
    source_sheet: str | None
    clicks_source: ClicksSource
    dimensions: list[DimensionInfo]
    extra_metrics: list[MetricInfo]
    has_link_clicks: bool
    # From the title line Ads Manager writes above the header (the ad account's name).
    account_name: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def rows(self) -> list[UnifiedCampaignRow]:
        """Every export row as the wire contract, built on demand (never stored with the dataset).

        For inspection and tests; request paths build only the rows they return.
        """
        dimension_keys = [info.key for info in self.dimensions]
        extra_keys = [info.key for info in self.extra_metrics]
        return [contract_row(record, dimension_keys, extra_keys) for record in self.frame.to_dict("records")]


class NormalizationError(ValueError):
    """The export is structurally invalid. The message is safe to return to the client."""


# --------------------------------------------------------------------------- column registry

_HEADER_SCAN_ROWS = 25
_HEADER_ANCHOR = "campaign name"
_PREFERRED_SHEETS = ("Raw Data Report",)

DIM_PREFIX = "dim_"
EXTRA_PREFIX = "xm_"
PLATFORM_COLUMN = f"{DIM_PREFIX}publisher_platform"
# The row's breakdown level: its specific (non-"all") dimension columns, sorted and joined.
LEVEL_COLUMN = "level"


def level_key(columns: Iterable[str]) -> str:
    """Canonical name of a breakdown level, shared by the normalizer and the aggregator."""
    return "|".join(sorted(columns))


def level_keys(dimensions: pd.DataFrame) -> pd.Series:
    """The level of every row, computed once at upload so requests compare a plain column."""
    specific = dimensions.ne(ALL).to_numpy()
    names = list(dimensions.columns)
    return pd.Series(
        [level_key(name for name, flag in zip(names, flags, strict=True) if flag) for flags in specific],
        index=dimensions.index,
        dtype=object,
    )


def _compile(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern)


# Core metrics and identity columns: normalized header -> canonical key.
_CORE_COLUMNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (key, _compile(pattern))
    for key, pattern in (
        ("campaign_name", r"campaign name"),
        ("reach", r"reach"),
        ("impressions", r"impressions"),
        ("frequency_reported", r"frequency"),
        ("amount_spent", r"amount spent(?: \((?P<currency>[a-z]{3})\))?"),
        ("result_type", r"result type"),
        ("results", r"results"),
        ("cost_per_result_reported", r"cost per results?(?: \([a-z]{3}\))?"),
        ("clicks", r"clicks \(all\)"),
        ("cpc_all_reported", r"cpc \(all\)(?: \([a-z]{3}\))?"),
        ("link_clicks", r"link clicks"),
        ("reporting_start", r"reporting starts"),
        ("reporting_end", r"reporting ends"),
        ("day", r"day"),
    )
)

# Campaign attributes: constant per campaign, inherited by nested rows, not a breakdown level.
_ATTRIBUTE_COLUMNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (key, _compile(pattern))
    for key, pattern in (
        ("objective", r"objective"),
        ("account_name", r"account name"),
        ("campaign_id", r"campaign id"),
    )
)
ATTRIBUTE_KEYS = tuple(key for key, _ in _ATTRIBUTE_COLUMNS)

# Meta breakdown columns, keyed by their Graph API names.
_DIMENSION_COLUMNS: tuple[tuple[str, str, re.Pattern[str]], ...] = tuple(
    (key, label, _compile(pattern))
    for key, label, pattern in (
        ("publisher_platform", "Platform", r"platform"),
        ("age", "Age", r"age"),
        ("gender", "Gender", r"gender"),
        ("country", "Country", r"country"),
        ("region", "Region", r"region"),
        ("dma", "DMA region", r"dma region|dma"),
        ("platform_position", "Placement", r"placement|platform position"),
        ("impression_device", "Impression device", r"impression device"),
        ("device_platform", "Device platform", r"device platform"),
        ("adset_name", "Ad set", r"ad set name"),
        ("adset_id", "Ad set ID", r"ad set id"),
        ("ad_name", "Ad", r"ad name"),
        ("ad_id", "Ad ID", r"ad id"),
    )
)

# Standard additive metric columns. Ratio columns Meta also exports (CTR, CPM, ROAS, ...) are
# ignored and recomputed from these, so a ratio is never summed.
_EXTRA_METRIC_COLUMNS: tuple[tuple[str, str, MetricKind, re.Pattern[str]], ...] = tuple(
    (key, label, kind, _compile(pattern))
    for key, label, kind, pattern in (
        ("landing_page_views", "Landing page views", "count", r"(website )?landing page views"),
        ("outbound_clicks", "Outbound clicks", "count", r"outbound clicks"),
        # "Purchase events" so it is not confused with the purchase *results* family total.
        ("purchases", "Purchase events", "count", r"(website )?purchases"),
        ("purchase_value", "Purchase value", "currency", r"(website )?purchases? conversion value(?: \([a-z]{3}\))?"),
        ("leads", "Leads", "count", r"(website |meta |on-facebook )?leads"),
        ("adds_to_cart", "Adds to cart", "count", r"(website )?adds to cart"),
        ("checkouts_initiated", "Checkouts initiated", "count", r"(website )?checkouts initiated"),
        ("registrations", "Registrations completed", "count", r"(website )?registrations completed"),
        ("messaging_conversations", "Messaging conversations", "count", r"messaging conversations started"),
        ("app_installs", "App installs", "count", r"(mobile )?app installs"),
        ("thruplays", "ThruPlays", "count", r"thruplays"),
        ("video_plays_3s", "3-second video plays", "count", r"3-second video plays"),
        ("post_engagements", "Post engagements", "count", r"post engagements?"),
    )
)
PURCHASE_ROAS = MetricInfo("purchase_roas", "Purchase ROAS", "ratio")

# Settings-style text columns Ads Manager can add; they describe delivery, not performance.
_IGNORED_TEXT = _compile(
    r"attribution setting|(campaign |ad set |ad )?delivery( status| level)?|(ad set |campaign )?budget( type)?|"
    r"bid( strategy| type)?|starts|ends|last significant edit|.*ranking|currency"
)

_REQUIRED_COLUMNS = frozenset({"campaign_name", "reach", "impressions", "amount_spent"})
_CORE_TEXT = ("campaign_name", "result_type")
_CORE_NUMERIC = (
    "reach", "impressions", "amount_spent", "results", "frequency_reported",
    "cost_per_result_reported", "clicks", "cpc_all_reported", "link_clicks",
)
_METRIC_PRESENCE_COLUMNS = ["reach", "impressions", "amount_spent"]

_TOTAL_LABEL = _compile(r"(?i)(grand\s+)?totals?")
_NUMBER = _compile(r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
_ISO_DATE = _compile(r"\d{4}-\d{2}-\d{2}")

_CLICK_INTEGRITY_TOLERANCE = 0.01
_CROSS_CHECK_TOLERANCE = 0.01
_MAX_LISTED_ISSUES = 5

_CENT = Decimal("0.01")


# --------------------------------------------------------------------------- math guards

def safe_div(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    """Element-wise division that yields 0.0 wherever the denominator is 0, negative, NaN or infinite.

    Pandas does not raise on division by zero (it returns inf/NaN), so the guard is explicit.
    """
    num = numerator.astype("float64")
    den = denominator.astype("float64")
    valid = num.notna() & den.notna() & (den > 0) & (den != math.inf)
    quotient = num.where(valid).div(den.where(valid))
    finite = quotient.notna() & (quotient.abs() != math.inf)
    return quotient.where(finite, 0.0)


def safe_ratio(numerator: float, denominator: float) -> float:
    """Scalar form of ``safe_div`` with the identical guard, in plain Python (it runs per group)."""
    num = float(numerator)
    den = float(denominator)
    if math.isnan(num) or math.isnan(den) or den <= 0 or math.isinf(den):
        return 0.0
    quotient = num / den
    return quotient if math.isfinite(quotient) else 0.0


def round2(value: float) -> float:
    """Round half-up to 2 places. ``repr`` gives the shortest exact float text, so 1.005 -> 1.01."""
    number = float(value)
    if not math.isfinite(number):
        return 0.0
    return float(Decimal(repr(number)).quantize(_CENT, rounding=ROUND_HALF_UP))


def cost_multiplier(basis: str) -> float:
    """Meta prices awareness results per 1,000; everything else per result."""
    return 1000.0 if basis == "thousand" else 1.0


# --------------------------------------------------------------------------- public entrypoint

def normalize_export(
    payload: bytes,
    filename: str,
    *,
    sheet: str | None = None,
    settings: Settings | None = None,
) -> NormalizedReport:
    settings = settings or get_settings()
    kind = sniff_upload(payload, filename, settings)

    if kind is UploadKind.XLSX:
        source_sheet, grid = _read_xlsx_grid(payload, settings, sheet)
    else:
        if sheet is not None:
            raise NormalizationError("CSV uploads do not have sheets.")
        source_sheet, grid = None, _read_csv_grid(payload, settings)

    header_index = _locate_header(grid)
    if header_index is None:
        raise NormalizationError(f"No 'Campaign name' header found in the first {_HEADER_SCAN_ROWS} rows.")

    warnings: list[str] = []
    layout = _classify_columns(grid, header_index, warnings)
    frame = _build_frame(grid, header_index, layout)
    if len(frame) > settings.max_data_rows:
        raise NormalizationError(f"The export exceeds the {settings.max_data_rows} row limit.")

    frame = _drop_non_tabular_rows(frame)
    frame = _coerce_types(frame, layout)
    frame, is_total = _bind_nested_rows(frame, layout)
    clicks_source = _apply_metrics(frame, layout, warnings)

    totals = frame.loc[is_total]
    data = frame.loc[~is_total].reset_index(drop=True)
    if data.empty:
        raise NormalizationError("The export contains no campaign rows.")

    data = _map_platforms(data, warnings)
    data = _resolve_grain(data, layout, clicks_source, warnings)
    _check_against_meta(data, warnings)
    _check_parent_child_consistency(data, layout, clicks_source, warnings)
    _check_duplicate_keys(data, layout, warnings)
    data[LEVEL_COLUMN] = level_keys(data[_dimension_columns(layout)])

    dimensions = _describe_dimensions(data, layout)
    extra_metrics = [MetricInfo(key, label, kind) for key, label, kind in layout.extra_metrics]
    if any(info.key == "purchase_value" for info in extra_metrics):
        extra_metrics.append(PURCHASE_ROAS)

    return NormalizedReport(
        frame=data[_frame_columns(layout)].copy(),
        account_total=_account_total(totals, clicks_source, warnings),
        currency=layout.currency,
        source_sheet=source_sheet,
        clicks_source=clicks_source,
        dimensions=dimensions,
        extra_metrics=extra_metrics,
        has_link_clicks=layout.has_link_clicks,
        account_name=_title_line(grid, header_index),
        warnings=warnings,
    )


# --------------------------------------------------------------------------- reading

Grid = list[tuple[int, tuple[Any, ...]]]


def _read_xlsx_grid(payload: bytes, settings: Settings, sheet: str | None) -> tuple[str, Grid]:
    assert_safe_xlsx(payload, settings)
    try:
        with catch_warnings():
            # Meta exports ship without a default cell style; openpyxl warns and substitutes one.
            filterwarnings("ignore", message="Workbook contains no default style", category=UserWarning)
            workbook = openpyxl.load_workbook(io.BytesIO(payload), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl surfaces many parser exception types
        raise NormalizationError("The workbook could not be parsed.") from exc

    try:
        names = workbook.sheetnames
        if sheet is not None:
            if sheet not in names:
                raise NormalizationError(f"Sheet '{sheet}' was not found in the workbook.")
            candidates = [sheet]
        else:
            # Formatted and raw sheets hold the same numbers: parse exactly one, never both.
            candidates = [n for n in _PREFERRED_SHEETS if n in names] + [n for n in names if n not in _PREFERRED_SHEETS]

        for name in candidates:
            worksheet = workbook[name]
            if not hasattr(worksheet, "iter_rows"):  # chartsheets carry no cells
                continue
            grid = _collect_rows(worksheet.iter_rows(min_row=1, values_only=True), settings)
            if _locate_header(grid) is not None:
                return name, grid
    finally:
        workbook.close()

    raise NormalizationError("No sheet contains a 'Campaign name' header.")


def _read_csv_grid(payload: bytes, settings: Settings) -> Grid:
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise NormalizationError("The CSV is not valid UTF-8.") from exc
    try:
        return _collect_rows(csv.reader(io.StringIO(text, newline="")), settings)
    except csv.Error as exc:
        raise NormalizationError("The CSV is malformed.") from exc


def _collect_rows(rows: Iterable[Iterable[Any]], settings: Settings) -> Grid:
    """Keep non-blank rows with their 1-based source row number, enforcing row and column caps."""
    grid: Grid = []
    limit = settings.max_data_rows + _HEADER_SCAN_ROWS
    for row_number, row in enumerate(rows, start=1):
        cells = tuple(row)
        if all(_is_blank(cell) for cell in cells):
            continue
        if len(cells) > settings.max_columns:
            if any(not _is_blank(cell) for cell in cells[settings.max_columns:]):
                raise NormalizationError(f"The export exceeds the {settings.max_columns} column limit.")
            cells = cells[: settings.max_columns]
        grid.append((row_number, cells))
        if len(grid) > limit:
            raise NormalizationError(f"The export exceeds the {settings.max_data_rows} row limit.")
    return grid


_METADATA_TEXT = _compile(r"(?i)report period:.*|this is raw data.*|.*see sheet \d.*")


def _title_line(grid: Grid, header_index: int) -> str | None:
    """The first free-text cell above the header: Ads Manager puts the account name there."""
    for _, cells in grid[:header_index]:
        for cell in cells:
            if isinstance(cell, str) and not _is_blank(cell) and not _METADATA_TEXT.fullmatch(cell.strip()):
                return sanitize_cell_text(cell)
    return None


def _locate_header(grid: Grid) -> int | None:
    for index, (_, cells) in enumerate(grid[:_HEADER_SCAN_ROWS]):
        if any(isinstance(cell, str) and _normalize_label(cell) == _HEADER_ANCHOR for cell in cells):
            return index
    return None


# --------------------------------------------------------------------------- column layout

@dataclass
class _Layout:
    positions: dict[int, str] = field(default_factory=dict)  # sheet column -> frame column
    dimensions: list[tuple[str, str]] = field(default_factory=list)  # (key, label)
    extra_metrics: list[tuple[str, str, MetricKind]] = field(default_factory=list)
    attributes: list[str] = field(default_factory=list)
    currency: str | None = None
    has_platform: bool = False
    has_link_clicks: bool = False
    has_day: bool = False

    def present(self, column: str) -> bool:
        return column in self.positions.values()


def _classify_columns(grid: Grid, header_index: int, warnings: list[str]) -> _Layout:
    _, header = grid[header_index]
    data_rows = [cells for _, cells in grid[header_index + 1:]]
    layout = _Layout()
    generic: list[tuple[int, str]] = []
    used_keys: set[str] = set()

    def claim(position: int, column: str, label: str) -> None:
        if column in layout.positions.values():
            raise NormalizationError(f"The column '{label}' appears more than once.")
        layout.positions[position] = column

    for position, label in enumerate(header):
        if not isinstance(label, str) or _is_blank(label):
            continue  # spacer columns and the empty column A
        normalized = _normalize_label(label)
        clean_label = sanitize_cell_text(label)

        core = _match(_CORE_COLUMNS, normalized)
        if core:
            key, groups = core
            claim(position, key, clean_label)
            if groups.get("currency"):
                layout.currency = groups["currency"].upper()
            continue
        attribute = _match(_ATTRIBUTE_COLUMNS, normalized)
        if attribute:
            claim(position, attribute[0], clean_label)
            layout.attributes.append(attribute[0])
            continue
        dimension = next(((k, lbl) for k, lbl, p in _DIMENSION_COLUMNS if p.fullmatch(normalized)), None)
        if dimension:
            claim(position, f"{DIM_PREFIX}{dimension[0]}", clean_label)
            layout.dimensions.append(dimension)
            used_keys.add(dimension[0])
            continue
        extra = next(((k, lbl, kind) for k, lbl, kind, p in _EXTRA_METRIC_COLUMNS if p.fullmatch(normalized)), None)
        if extra:
            claim(position, f"{EXTRA_PREFIX}{extra[0]}", clean_label)
            layout.extra_metrics.append(extra)
            continue
        if _IGNORED_TEXT.fullmatch(normalized):
            continue
        generic.append((position, clean_label))

    # Unknown columns: numbers (Meta's ratio columns such as CTR, CPM, Result rate) are recomputed
    # or not needed; text is a breakdown Ads Manager added, so it is kept rather than dropped.
    kept: list[str] = []
    for position, label in generic:
        values = [cells[position] for cells in data_rows if position < len(cells) and not _is_blank(cells[position])]
        if all(_looks_numeric(value) for value in values):
            continue
        key = _unique_key(_slug(label) or f"column_{position + 1}", used_keys)
        used_keys.add(key)
        layout.positions[position] = f"{DIM_PREFIX}{key}"
        layout.dimensions.append((key, label))
        kept.append(label)
    if kept:
        warnings.append(f"Column(s) {', '.join(repr(k) for k in kept)} are not standard Meta columns; they are kept as breakdowns.")

    present = set(layout.positions.values())
    missing = _REQUIRED_COLUMNS - present
    if not ({"reporting_start", "reporting_end"} <= present or "day" in present):
        missing |= {"reporting_start", "reporting_end"}
    if missing:
        raise NormalizationError(f"Missing required column(s): {', '.join(sorted(missing))}.")

    layout.has_platform = PLATFORM_COLUMN in present
    layout.has_link_clicks = "link_clicks" in present
    layout.has_day = "day" in present
    if not layout.has_platform:
        layout.dimensions.insert(0, ("publisher_platform", "Platform"))
    return layout


def _match(patterns: tuple[tuple[str, re.Pattern[str]], ...], normalized: str) -> tuple[str, dict[str, str]] | None:
    for key, pattern in patterns:
        match = pattern.fullmatch(normalized)
        if match:
            return key, {k: v for k, v in match.groupdict().items() if v}
    return None


def _build_frame(grid: Grid, header_index: int, layout: _Layout) -> pd.DataFrame:
    records = []
    for row_number, cells in grid[header_index + 1:]:
        record: dict[str, Any] = {"source_row": row_number}
        for position, column in layout.positions.items():
            value = cells[position] if position < len(cells) else None
            if isinstance(value, str):
                value = sanitize_cell_text(value) or None
            record[column] = value
        records.append(record)

    frame = pd.DataFrame.from_records(records, columns=["source_row", *layout.positions.values()]).astype(object)
    defaults = [*_CORE_TEXT, *_CORE_NUMERIC, "reporting_start", "reporting_end", "day", *ATTRIBUTE_KEYS, PLATFORM_COLUMN]
    for column in defaults:
        if column not in frame.columns:
            frame[column] = None
    return frame


# --------------------------------------------------------------------------- transformation

def _dimension_columns(layout: _Layout) -> list[str]:
    return [f"{DIM_PREFIX}{key}" for key, _ in layout.dimensions]


def _drop_non_tabular_rows(frame: pd.DataFrame) -> pd.DataFrame:
    """Footnotes and stray text lines carry no metric values."""
    has_metrics = ~frame[_METRIC_PRESENCE_COLUMNS].map(_is_blank).all(axis=1)
    return frame.loc[has_metrics].reset_index(drop=True)


def _coerce_types(frame: pd.DataFrame, layout: _Layout) -> pd.DataFrame:
    frame = frame.copy()
    source_rows = frame["source_row"].tolist()

    for column in (*_CORE_TEXT, *ATTRIBUTE_KEYS, *_dimension_columns(layout)):
        frame[column] = pd.Series([_to_text(value) for value in frame[column]], index=frame.index, dtype=object)

    numeric = [*_CORE_NUMERIC, *(f"{EXTRA_PREFIX}{key}" for key, _, _ in layout.extra_metrics)]
    for column in numeric:
        frame[column] = pd.Series(
            [_to_number(value, column.removeprefix(EXTRA_PREFIX), row) for value, row in zip(frame[column], source_rows, strict=True)],
            index=frame.index,
            dtype="float64",
        )

    def dates(column: str, required: bool) -> pd.Series:
        return pd.Series(
            [_to_iso_date(value, column, row, required) for value, row in zip(frame[column], source_rows, strict=True)],
            index=frame.index,
            dtype=object,
        )

    if layout.has_day:
        # A time breakdown: each row covers exactly its day.
        day = dates("day", required=not layout.present("reporting_start"))
        start = dates("reporting_start", required=False) if layout.present("reporting_start") else day
        end = dates("reporting_end", required=False) if layout.present("reporting_end") else day
        frame["reporting_start"] = day.where(day.notna(), start)
        frame["reporting_end"] = day.where(day.notna(), end)
        missing = frame["reporting_start"].isna() | frame["reporting_end"].isna()
        if missing.any():
            raise NormalizationError(f"Rows without a reporting date at row(s) {_list_rows(frame, missing)}.")
    else:
        frame["reporting_start"] = dates("reporting_start", required=True)
        frame["reporting_end"] = dates("reporting_end", required=True)

    inverted = frame["reporting_start"] > frame["reporting_end"]
    if inverted.any():
        raise NormalizationError(f"Reporting starts after it ends at row(s) {_list_rows(frame, inverted)}.")

    for column in ("reach", "impressions"):
        values = frame[column].fillna(0.0)
        fractional = (values - values.round()).abs() > 1e-9
        if fractional.any():
            raise NormalizationError(f"'{column}' must be a whole number at row(s) {_list_rows(frame, fractional)}.")
        frame[column] = values

    for column in ("amount_spent", "results", *(f"{EXTRA_PREFIX}{key}" for key, _, _ in layout.extra_metrics)):
        frame[column] = frame[column].fillna(0.0)
    if layout.has_link_clicks:
        frame["link_clicks"] = frame["link_clicks"].fillna(0.0)

    return frame


def _bind_nested_rows(frame: pd.DataFrame, layout: _Layout) -> tuple[pd.DataFrame, pd.Series]:
    """Separate the account totals row and forward-fill nested breakdown rows onto their parent campaign.

    A row with a blank campaign name is a child when any breakdown carries a specific value,
    and the account total when every breakdown is blank. The totals row is a barrier, so a child
    can never inherit across it (it sits last in the formatted sheet).
    """
    frame = frame.copy()
    dim_columns = _dimension_columns(layout)
    dims = frame[dim_columns]
    blank = dims.isna()
    allish = blank | dims.map(lambda value: isinstance(value, str) and value.lower() == ALL)

    campaign_blank = frame["campaign_name"].isna()
    labelled_total = frame["campaign_name"].map(lambda value: bool(value and _TOTAL_LABEL.fullmatch(value)))
    is_total = (campaign_blank & blank.all(axis=1)) | labelled_total
    is_child = campaign_blank & ~allish.all(axis=1)
    parentless = campaign_blank & ~is_total & ~is_child

    positions = pd.Series(np.arange(len(frame), dtype="float64"), index=frame.index)
    anchor = positions.mask(is_child).mask(is_total, -1.0)
    parent = anchor.ffill()
    orphans = (is_child & (parent.isna() | (parent < 0))) | parentless
    if orphans.any():
        raise NormalizationError(f"Breakdown row(s) without a parent campaign at row(s) {_list_rows(frame, orphans)}.")

    parent_index = parent.where(is_child, positions).astype(int).to_numpy()
    for column in ("campaign_name", *ATTRIBUTE_KEYS):
        values = frame[column].to_numpy(dtype=object)
        frame[column] = pd.Series(values[parent_index], index=frame.index, dtype=object).where(is_child, frame[column])

    for column in dim_columns:
        frame[column] = frame[column].map(lambda value: ALL if value is None or str(value).lower() == ALL else value)
    frame[PLATFORM_COLUMN] = frame[PLATFORM_COLUMN].map(lambda value: str(value).lower())
    return frame, is_total


def _apply_metrics(frame: pd.DataFrame, layout: _Layout, warnings: list[str]) -> ClicksSource:
    """Add clicks, result classification and the derived ratios in place, at full precision."""
    clicks_source: ClicksSource
    if frame["clicks"].notna().any():
        clicks_source = "column"
        frame["clicks"] = frame["clicks"].fillna(0.0)
    elif frame["cpc_all_reported"].notna().any():
        clicks_source = "derived_from_cpc_all"
        # Meta leaves CPC blank when a row has no clicks, so a missing CPC means zero clicks.
        derived = safe_div(frame["amount_spent"], frame["cpc_all_reported"])
        drifted = (derived - derived.round()).abs() > _CLICK_INTEGRITY_TOLERANCE
        if drifted.any():
            warnings.append(
                f"Clicks derived from 'Amount spent / CPC (all)' are not whole numbers at row(s) "
                f"{_list_rows(frame, drifted)}; values were rounded."
            )
        frame["clicks"] = derived.round()
    else:
        clicks_source = "unavailable"
        warnings.append("The export has neither 'Clicks (all)' nor 'CPC (all)'; CTR and CPC are reported as 0.00.")

    frame["result_type"] = frame["result_type"].fillna("")
    infos = {label: classify_result_type(label) for label in frame["result_type"].unique()}
    frame["result_family"] = frame["result_type"].map(lambda label: infos[label].family)
    frame["result_additive"] = frame["result_type"].map(lambda label: infos[label].additive)
    frame["cost_basis"] = frame["result_type"].map(lambda label: infos[label].cost_basis)
    unrecognised = sorted(label for label, info in infos.items() if not info.recognised)
    if unrecognised:
        warnings.append(
            f"Result type(s) {', '.join(repr(u) for u in unrecognised)} are not standard Meta types and are grouped "
            "under 'other'. Map custom conversions to a family in backend/config/result_types.json."
        )

    multiplier = frame["cost_basis"].map(cost_multiplier)
    frame["frequency"] = safe_div(frame["impressions"], frame["reach"])
    frame["cost_per_result"] = safe_div(frame["amount_spent"], frame["results"]) * multiplier
    frame["ctr"] = safe_div(frame["clicks"], frame["impressions"]) * 100
    frame["cpc"] = safe_div(frame["amount_spent"], frame["clicks"])
    if layout.has_link_clicks:
        frame["link_ctr"] = safe_div(frame["link_clicks"], frame["impressions"]) * 100
        frame["link_cpc"] = safe_div(frame["amount_spent"], frame["link_clicks"])
    else:
        frame["link_ctr"] = np.nan
        frame["link_cpc"] = np.nan
    if any(key == "purchase_value" for key, _, _ in layout.extra_metrics):
        frame[f"{EXTRA_PREFIX}{PURCHASE_ROAS.key}"] = safe_div(frame[f"{EXTRA_PREFIX}purchase_value"], frame["amount_spent"])
    frame["aggregated"] = False
    return clicks_source


def _map_platforms(data: pd.DataFrame, warnings: list[str]) -> pd.DataFrame:
    unexpected = sorted(set(data[PLATFORM_COLUMN]) - PLATFORMS)
    if unexpected:
        warnings.append(f"Unrecognised platform value(s) {unexpected} were mapped to 'unknown'.")
        data = data.assign(**{PLATFORM_COLUMN: data[PLATFORM_COLUMN].where(data[PLATFORM_COLUMN].isin(PLATFORMS), "unknown")})
    return data


def _describe_dimensions(data: pd.DataFrame, layout: _Layout) -> list[DimensionInfo]:
    described = []
    for key, label in layout.dimensions:
        values = sorted({str(v) for v in data[f"{DIM_PREFIX}{key}"] if v != ALL})
        if values:
            described.append(DimensionInfo(key=key, label=label, values=values))
    return described


# --------------------------------------------------------------------------- verification

def _check_against_meta(data: pd.DataFrame, warnings: list[str]) -> None:
    """Recomputed values must agree with the figures Meta printed in the export."""
    for computed, reported in (("cost_per_result", "cost_per_result_reported"), ("frequency", "frequency_reported")):
        comparable = data[reported].notna()
        mismatch = comparable & ((data[computed] - data[reported]).abs() > _CROSS_CHECK_TOLERANCE)
        if mismatch.any():
            warnings.append(
                f"Computed {computed} differs from Meta's reported value by more than "
                f"{_CROSS_CHECK_TOLERANCE} at row(s) {_list_rows(data, mismatch)}."
            )


_METRIC_WORDS = {"impressions": "impressions", "amount_spent": "spend", "clicks": "clicks"}


def _check_parent_child_consistency(data: pd.DataFrame, layout: _Layout, clicks_source: ClicksSource, warnings: list[str]) -> None:
    """A campaign's total row must equal the sum of its rows for any single breakdown.

    Reach is deliberately excluded: unique people are not additive across breakdown values.
    """
    dim_columns = _dimension_columns(layout)
    keys = ["campaign_name", "reporting_start", "reporting_end"]
    specific = data[dim_columns].ne(ALL)
    parents = data.loc[~specific.any(axis=1)]
    if parents.empty or parents.duplicated(keys).any():
        return

    additive = {"impressions": 0.5, "amount_spent": 0.05}
    if clicks_source != "unavailable":
        additive["clicks"] = 0.5

    for (_, label), column in zip(layout.dimensions, dim_columns, strict=True):
        children = data.loc[specific[column] & (specific.sum(axis=1) == 1)]
        if children.empty:
            continue
        sums = children.groupby(keys, sort=False)[list(additive)].sum().add_suffix("_children")
        joined = parents.set_index(keys)[list(additive)].join(sums, how="inner")
        for metric, tolerance in additive.items():
            gap = (joined[metric] - joined[f"{metric}_children"]).abs()
            off = gap > tolerance
            if off.any():
                campaigns = sorted({index[0] for index in joined.index[off]})
                warnings.append(
                    f"{label} rows do not add up to the campaign total for {_METRIC_WORDS[metric]} "
                    f"(largest gap {gap.max():.2f}) in: {_truncate_list(campaigns)}."
                )


# --------------------------------------------------------------------------- grain (MANIFESTO §2c)

# Reconciliation tolerances, from how Meta writes the numbers rather than chosen for comfort:
# impressions and clicks are whole numbers, and spend is rounded to the cent on every row.
_WHOLE_NUMBER_TOLERANCE = 0.5
_CENT_ROUNDING_PER_ROW = 0.005

Span = tuple[int, int]  # (first day, last day) as date ordinals, inclusive


def _span(row: Mapping[str, Any]) -> Span:
    return date.fromisoformat(row["reporting_start"]).toordinal(), date.fromisoformat(row["reporting_end"]).toordinal()


def _contains(outer: Span, inner: Span) -> bool:
    return outer != inner and outer[0] <= inner[0] and inner[1] <= outer[1]


def _day_numbers(iso_dates: pd.Series) -> np.ndarray:
    """ISO dates as day ordinals; each distinct date is parsed once."""
    ordinals = {value: date.fromisoformat(value).toordinal() for value in iso_dates.unique()}
    return iso_dates.map(ordinals).to_numpy()


def _tiles(outer: Span, parts: list[Span]) -> bool:
    """True when ``parts`` cover every day of ``outer`` exactly once, with no gap."""
    ordered = sorted(parts)
    if not ordered or ordered[0][0] != outer[0] or ordered[-1][1] != outer[1]:
        return False
    return all(nxt[0] == prev[1] + 1 for prev, nxt in zip(ordered, ordered[1:], strict=False))


def _resolve_grain(data: pd.DataFrame, layout: _Layout, clicks_source: ClicksSource, warnings: list[str]) -> pd.DataFrame:
    """Keep exactly one time grain for each campaign and breakdown slice.

    Rows for the same slice whose reporting periods nest (a period total and its daily rows)
    describe the same delivery twice, so they must never be summed together:

    * the finest rows are kept when they cover every day of the enclosing period exactly once,
      and the enclosing rows are dropped after reconciling the two;
    * otherwise the enclosing period total is kept and the incomplete finer rows are dropped,
      because the days alone would undercount and splitting a total across days would be a guess;
    * periods that overlap without one containing the other cannot be attributed to days at
      all, so the export is rejected.
    """
    entity = ["campaign_name", *ATTRIBUTE_KEYS, *_dimension_columns(layout)]
    keep = pd.Series(True, index=data.index)
    replaced: list[str] = []
    kept_totals: list[str] = []
    mismatches: list[str] = []
    starts = _day_numbers(data["reporting_start"])
    ends = _day_numbers(data["reporting_end"])

    for positions in data.groupby(entity, sort=False, dropna=False).indices.values():
        if len(positions) < 2:
            continue
        spans: dict[int, Span] = {
            int(data.index[p]): (int(starts[p]), int(ends[p])) for p in positions
        }
        # Sorted by start, longest first: a period's containers always come before it.
        distinct = sorted(set(spans.values()), key=lambda s: (s[0], -s[1]))
        if len(distinct) < 2:
            continue

        # One pass with a stack of open periods: a period that starts inside the open one but
        # ends after it overlaps without nesting; any period inside another means nesting.
        open_spans: list[Span] = []
        nested = False
        for span in distinct:
            while open_spans and open_spans[-1][1] < span[0]:
                open_spans.pop()
            if open_spans and span[1] > open_spans[-1][1]:
                clash = (open_spans[-1], span)
                rows = [index for index, s in spans.items() if s in clash]
                raise NormalizationError(
                    f"Rows {_truncate_list([str(data.at[r, 'source_row']) for r in rows])} cover overlapping reporting "
                    "periods for the same campaign and breakdown, and neither contains the other, so their numbers "
                    "cannot be assigned to days. Export one time breakdown at a time."
                )
            nested = nested or bool(open_spans)
            open_spans.append(span)
        if not nested:
            continue  # only disjoint periods (e.g. daily rows): one grain already

        # With no partial overlaps the periods form nested groups: each outermost period with
        # everything inside it, in sorted order.
        groups: list[tuple[Span, list[Span]]] = []
        for span in distinct:
            if groups and span[0] <= groups[-1][0][1]:
                groups[-1][1].append(span)
            else:
                groups.append((span, []))

        label = _slice_label(data.loc[int(data.index[positions[0]])], layout)
        for top, inside in groups:
            if not inside:
                continue
            # A leaf contains no other period: the next one (sorted) starts after it ends.
            leaves = [s for i, s in enumerate(inside) if i + 1 == len(inside) or inside[i + 1][0] > s[1]]
            leaf_rows = [index for index, span in spans.items() if span in leaves]
            enclosing_rows = [index for index, span in spans.items() if span == top or (span in inside and span not in leaves)]
            # Two rows for the same leaf period (same name, no Campaign ID) make coverage unprovable.
            unambiguous = len(leaf_rows) == len(leaves)

            if unambiguous and _tiles(top, leaves):
                keep.loc[enclosing_rows] = False
                replaced.append(label)
                top_rows = [index for index, span in spans.items() if span == top]
                if len(top_rows) == 1:
                    mismatches.extend(_reconcile(data.loc[top_rows[0]], data.loc[leaf_rows], label, clicks_source))
            else:
                keep.loc[[index for index, span in spans.items() if span in inside]] = False
                kept_totals.append(label)

    if replaced:
        warnings.append(
            f"Period totals were replaced by their daily (or finer) rows for {_truncate_list(sorted(set(replaced)))}, "
            "so each day is counted once and date ranges can filter them."
        )
    if kept_totals:
        warnings.append(
            f"Finer rows do not cover every day of the period for {_truncate_list(sorted(set(kept_totals)))}; "
            "the period total is used instead, so those rows cannot be filtered by date."
        )
    warnings.extend(mismatches)
    return data.loc[keep].reset_index(drop=True)


def _reconcile(total: pd.Series, parts: pd.DataFrame, label: str, clicks_source: ClicksSource) -> list[str]:
    """Compare a dropped period total with the sum of the rows that replace it."""
    checks: list[tuple[str, str, float]] = [
        ("impressions", "impressions", _WHOLE_NUMBER_TOLERANCE),
        ("amount_spent", "spend", _CENT_ROUNDING_PER_ROW * (len(parts) + 1)),
    ]
    if clicks_source == "column":
        checks.append(("clicks", "clicks", _WHOLE_NUMBER_TOLERANCE))
    types = set(parts["result_type"]) | {total["result_type"]}
    if len(types) == 1 and bool(parts["result_additive"].all()) and total["result_family"] != "none":
        checks.append(("results", "results", _WHOLE_NUMBER_TOLERANCE))

    found = []
    for column, word, tolerance in checks:
        gap = float(total[column]) - float(parts[column].sum())
        if abs(gap) > tolerance:
            found.append(f"{word} {float(parts[column].sum()):,.2f} vs {float(total[column]):,.2f}")
    if not found:
        return []
    return [f"For {label}, the daily rows do not add up to the period total Meta reported ({'; '.join(found)}). The daily rows are used."]


def _slice_label(row: pd.Series, layout: _Layout) -> str:
    values = [str(row[column]) for column in _dimension_columns(layout) if row[column] != ALL]
    return " · ".join([str(row["campaign_name"]), *values])


def _check_duplicate_keys(data: pd.DataFrame, layout: _Layout, warnings: list[str]) -> None:
    """Flag rows that cannot be told apart. They are never dropped or merged.

    Without Campaign ID or Ad ID, two rows with the same name, breakdown values and period may be
    two real campaigns or ads (paused ads with identical zero delivery are common), so removing
    or merging either one would be a guess. Both are kept and counted; the export decides.
    """
    key = ["campaign_name", "campaign_id", *_dimension_columns(layout), "reporting_start", "reporting_end"]
    duplicated = data.duplicated(key, keep=False)
    if not duplicated.any():
        return
    identical = data.duplicated([column for column in data.columns if column != "source_row"], keep=False)
    detail = f", of which rows {_list_rows(data, identical)} are identical in every field" if identical.any() else ""
    warnings.append(
        f"Rows {_list_rows(data, duplicated)} share the same campaign, breakdown values and reporting period{detail}. "
        "All are kept and counted: without Campaign ID or Ad ID they may be different campaigns or ads. "
        "Add an ID column to the export to tell them apart."
    )


# --------------------------------------------------------------------------- output

_BASE_FRAME_COLUMNS = [
    "campaign_name", *ATTRIBUTE_KEYS, "reach", "impressions", "clicks", "link_clicks", "amount_spent",
    "result_type", "result_family", "result_additive", "cost_basis", "results",
    "frequency", "cost_per_result", "ctr", "cpc", "link_ctr", "link_cpc",
    "reporting_start", "reporting_end", "aggregated", LEVEL_COLUMN,
]


def _frame_columns(layout: _Layout) -> list[str]:
    extras = [f"{EXTRA_PREFIX}{key}" for key, _, _ in layout.extra_metrics]
    if any(key == "purchase_value" for key, _, _ in layout.extra_metrics):
        extras.append(f"{EXTRA_PREFIX}{PURCHASE_ROAS.key}")
    return [*_BASE_FRAME_COLUMNS, *_dimension_columns(layout), *extras]


def _optional(value: Any) -> float | None:
    if value is None:
        return None
    number = float(value)
    return None if math.isnan(number) else number


def contract_row(record: Mapping[str, Any], dimension_keys: list[str], extra_keys: list[str]) -> UnifiedCampaignRow:
    """Build the wire row from a frame record (an export row, or a roll-up from the aggregator)."""
    reach = _optional(record["reach"])
    frequency = _optional(record["frequency"])
    results = _optional(record["results"])
    cost = _optional(record["cost_per_result"])
    link_clicks = _optional(record["link_clicks"])
    link_ctr = _optional(record["link_ctr"])
    link_cpc = _optional(record["link_cpc"])
    return UnifiedCampaignRow(
        campaign_name=record["campaign_name"],
        objective=record.get("objective"),
        platform=record[PLATFORM_COLUMN],
        dimensions={
            key: str(record[f"{DIM_PREFIX}{key}"])
            for key in dimension_keys
            if key != "publisher_platform" and record.get(f"{DIM_PREFIX}{key}", ALL) != ALL
        },
        reach=None if reach is None else int(reach),
        impressions=int(record["impressions"]),
        frequency=None if frequency is None else round2(frequency),
        amount_spent=round2(record["amount_spent"]),
        result_type=record["result_type"],
        result_family=record["result_family"],
        cost_basis=record["cost_basis"],
        results=None if results is None else round2(results),
        cost_per_result=None if cost is None else round2(cost),
        ctr=round2(record["ctr"]),
        cpc=round2(record["cpc"]),
        link_clicks=None if link_clicks is None else int(link_clicks),
        link_ctr=None if link_ctr is None else round2(link_ctr),
        link_cpc=None if link_cpc is None else round2(link_cpc),
        extra_metrics={
            key: round2(record[f"{EXTRA_PREFIX}{key}"])
            for key in extra_keys
            if _optional(record.get(f"{EXTRA_PREFIX}{key}")) is not None
        },
        reporting_start=record["reporting_start"],
        reporting_end=record["reporting_end"],
        aggregated=bool(record["aggregated"]),
    )


def _account_total(totals: pd.DataFrame, clicks_source: ClicksSource, warnings: list[str]) -> AccountTotal | None:
    if totals.empty:
        return None
    totals = totals.drop_duplicates([column for column in totals.columns if column != "source_row"])
    if len(totals) > 1:
        # Several totals (e.g. one per day plus one for the export): the account total is the
        # single row whose period spans all the others. Anything else is ambiguous.
        spans = [_span(row) for _, row in totals.iterrows()]
        spanning = [i for i, span in enumerate(spans) if all(span == other or _contains(span, other) for other in spans)]
        if len(spanning) != 1:
            warnings.append(f"Found {len(totals)} account total rows and none spans the others; no account total is used.")
            return None
        totals = totals.iloc[spanning]
    row = totals.iloc[0]
    return AccountTotal(
        reach=int(row["reach"]),
        impressions=int(row["impressions"]),
        frequency=round2(row["frequency"]),
        amount_spent=round2(row["amount_spent"]),
        clicks=None if clicks_source == "unavailable" else int(row["clicks"]),
        ctr=round2(row["ctr"]),
        cpc=round2(row["cpc"]),
        result_type=row["result_type"],
        reporting_start=row["reporting_start"],
        reporting_end=row["reporting_end"],
    )


# --------------------------------------------------------------------------- cell helpers

def _is_blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, float):
        return math.isnan(value)
    return False


def _looks_numeric(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    return isinstance(value, str) and bool(_NUMBER.fullmatch(value.strip().rstrip("%")))


def _normalize_label(label: str) -> str:
    return re.sub(r"\s+", " ", label.strip().lower())


def _slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:40]


def _unique_key(key: str, used: set[str]) -> str:
    reserved = used | {k for k, _, _ in _DIMENSION_COLUMNS}
    candidate, suffix = key, 2
    while candidate in reserved:
        candidate = f"{key}_{suffix}"
        suffix += 1
    return candidate


def _to_text(value: Any) -> str | None:
    if _is_blank(value):
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, float) and value.is_integer():
        value = int(value)  # IDs and numeric labels read from Excel as floats
    return sanitize_cell_text(str(value)) or None


def _to_number(value: Any, column: str, row: int) -> float:
    if _is_blank(value):
        return math.nan
    if isinstance(value, bool):
        raise NormalizationError(f"Row {row}: '{column}' is not numeric.")
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str) and _NUMBER.fullmatch(value.strip()):
        number = float(value.strip().replace(",", ""))
    else:
        raise NormalizationError(f"Row {row}: '{column}' is not numeric.")
    if not math.isfinite(number) or number < 0:
        raise NormalizationError(f"Row {row}: '{column}' must be a finite, non-negative number.")
    return number


def _to_iso_date(value: Any, column: str, row: int, required: bool = True) -> str | None:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str) and _ISO_DATE.fullmatch(value.strip()):
        try:
            return date.fromisoformat(value.strip()).isoformat()
        except ValueError:
            pass
    if not required and _is_blank(value):
        return None
    raise NormalizationError(f"Row {row}: '{column}' must be a date in YYYY-MM-DD format.")


def _list_rows(frame: pd.DataFrame, mask: pd.Series) -> str:
    return _truncate_list([str(row) for row in frame.loc[mask, "source_row"]])


def _truncate_list(items: list[str]) -> str:
    shown = ", ".join(items[:_MAX_LISTED_ISSUES])
    hidden = len(items) - _MAX_LISTED_ISSUES
    return f"{shown} (+{hidden} more)" if hidden > 0 else shown

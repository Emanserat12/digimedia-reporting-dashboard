"""Synthetic Meta Ads Manager exports for tests: Meta's real layout, entirely made-up data.

Reproduces what the parser must handle in a real export (an account title and "Report
Period" line above the header, a blank spacer column, a formatted sheet with nested platform
rows and the totals row last, a raw sheet with campaign names repeated and the totals row
first, clicks only as CPC (all), blank result cells, and platform spend that does not quite add
up to the campaign total), without any client's data. Expected values are derived from the
definitions below, never typed in.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from openpyxl import Workbook

ACCOUNT = "Northwind Studio"
START, END = "2026-03-01", "2026-03-28"
PERIOD_LABEL = "Report Period: Mar 1, 2026 - Mar 28, 2026"
# A custom conversion: tests map it to the purchase family (see conftest.py).
CUSTOM_CONVERSION = "OrderConfirmed"


@dataclass(frozen=True)
class PlatformRow:
    platform: str
    reach: int
    impressions: int
    spend: float
    clicks: int
    results: int


@dataclass(frozen=True)
class Campaign:
    name: str
    reach: int  # unique people across platforms: less than the sum of platform reach
    rows: tuple[PlatformRow, ...]
    # Meta's per-platform spend split is estimated; this is how far the campaign total sits from it.
    spend_drift: float = 0.0

    @property
    def impressions(self) -> int:
        return sum(r.impressions for r in self.rows)

    @property
    def spend(self) -> float:
        return round(sum(r.spend for r in self.rows) + self.spend_drift, 2)

    @property
    def clicks(self) -> int:
        return sum(r.clicks for r in self.rows)

    @property
    def results(self) -> int:
        return sum(r.results for r in self.rows)


CAMPAIGNS = (
    Campaign("Spring Launch", 9000, (
        PlatformRow("instagram", 6200, 21000, 512.40, 840, 21),
        PlatformRow("facebook", 3100, 9800, 198.75, 265, 6),
        PlatformRow("threads", 420, 900, 12.30, 45, 1),
        PlatformRow("whatsapp", 15, 22, 0.45, 0, 0),
    )),
    Campaign("Retargeting 30d", 4800, (
        PlatformRow("instagram", 3500, 15500, 401.20, 610, 18),
        PlatformRow("facebook", 1900, 7400, 160.55, 240, 5),
        PlatformRow("audience_network", 90, 380, 3.10, 14, 0),
    )),
    Campaign("Lookalike 1%", 6100, (
        PlatformRow("facebook", 4100, 17100, 355.60, 520, 9),
        PlatformRow("instagram", 2500, 8900, 230.15, 300, 7),
        PlatformRow("unknown", 10, 14, 0.25, 1, 0),
    ), spend_drift=0.22),
)
ACCOUNT_REACH = 17500

TOTAL_IMPRESSIONS = sum(c.impressions for c in CAMPAIGNS)
TOTAL_SPEND = round(sum(c.spend for c in CAMPAIGNS), 2)
TOTAL_CLICKS = sum(c.clicks for c in CAMPAIGNS)
TOTAL_RESULTS = sum(c.results for c in CAMPAIGNS)
PLATFORM_ROW_COUNT = sum(len(c.rows) for c in CAMPAIGNS)

PLATFORM_COLUMNS = [
    "Campaign name", "Platform", "Reach", "Impressions", "Frequency", "Amount spent (USD)", "Result type",
    "Cost per result", "Results", "Result rate", "CPC (all)", "Reporting starts", "Reporting ends", "Results (initial)",
]


def _metrics(reach: int, impressions: int, spend: float, clicks: int, results: int, result_type: str) -> list:
    """Reach … Results (initial), formatted the way Ads Manager writes them (blank when undefined)."""
    has_results = results > 0
    return [
        reach,
        impressions,
        round(impressions / reach, 8),
        spend,
        result_type if has_results else "",
        round(spend / results, 8) if has_results else "",
        results if has_results else "",
        round(results / impressions * 100, 8) if has_results else "",
        round(spend / clicks, 8) if clicks else "",
        START,
        END,
        "",
    ]


def _campaign_rows(campaign: Campaign, *, platforms: bool, nested: bool) -> list[list]:
    parent = _metrics(campaign.reach, campaign.impressions, campaign.spend, campaign.clicks, campaign.results, CUSTOM_CONVERSION)
    rows = [[campaign.name, "All", *parent] if platforms else [campaign.name, *parent]]
    if platforms:
        for row in campaign.rows:
            name = "" if nested else campaign.name
            rows.append([name, row.platform, *_metrics(row.reach, row.impressions, row.spend, row.clicks, row.results, CUSTOM_CONVERSION)])
    return rows


def _total_row(*, platforms: bool) -> list:
    metrics = _metrics(ACCOUNT_REACH, TOTAL_IMPRESSIONS, TOTAL_SPEND, TOTAL_CLICKS, 0, "")
    metrics[4] = "mixed"  # Ads Manager labels the account total's result type "mixed"
    return ["", "", *metrics] if platforms else ["", *metrics]


def build(*, platforms: bool = True, single_sheet: bool = False) -> bytes:
    """An .xlsx export: two sheets like Ads Manager's, or one raw sheet with the header in row 1."""
    columns = PLATFORM_COLUMNS if platforms else [c for c in PLATFORM_COLUMNS if c != "Platform"]
    workbook = Workbook()

    if single_sheet:
        sheet = workbook.active
        sheet.title = "Raw Data Report"
        sheet.append(columns)
        sheet.append(_total_row(platforms=platforms))
        for campaign in CAMPAIGNS:
            for row in _campaign_rows(campaign, platforms=platforms, nested=False):
                sheet.append(row)
    else:
        formatted = workbook.active
        formatted.title = "Formatted Report"
        formatted.append([None, ACCOUNT, "", None, PERIOD_LABEL])
        formatted.append([])
        # Column A is empty and a blank spacer column follows the name columns, as in Ads Manager.
        name_columns = 2 if platforms else 1
        formatted.append([None, *columns[:name_columns], "", *columns[name_columns:]])
        for campaign in CAMPAIGNS:
            for row in _campaign_rows(campaign, platforms=platforms, nested=True):
                formatted.append([None, *row[:name_columns], "", *row[name_columns:]])
        total = _total_row(platforms=platforms)
        formatted.append([None, *total[:name_columns], "", *total[name_columns:]])

        raw = workbook.create_sheet("Raw Data Report")
        raw.append([None, ACCOUNT, "This is raw data. See Sheet 1 for a formatted report.", None, PERIOD_LABEL])
        raw.append([])
        raw.append([None, *columns])
        raw.append([None, *_total_row(platforms=platforms)])
        for campaign in CAMPAIGNS:
            for row in _campaign_rows(campaign, platforms=platforms, nested=False):
                raw.append([None, *row])

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def campaign(name: str) -> Campaign:
    return next(c for c in CAMPAIGNS if c.name == name)

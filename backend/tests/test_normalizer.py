"""Normalizer tests.

Export-layout tests use tests/meta_export.py: Meta's real Ads Manager layout filled with
made-up data. No client export is read, copied or quoted anywhere in the test suite.
Synthetic CSV payloads cover the edge cases.
"""

import math

import pandas as pd
import pytest

from app.transformers.normalizer import (
    PLATFORM_COLUMN,
    NormalizationError,
    UnifiedCampaignRow,
    normalize_export,
    round2,
    safe_div,
    safe_ratio,
)
from tests import meta_export
from tests.meta_export import ACCOUNT, ACCOUNT_REACH, CAMPAIGNS, CUSTOM_CONVERSION, END, START, campaign

PLATFORM_VIEW = meta_export.build(platforms=True)
CAMPAIGN_VIEW = meta_export.build(platforms=False)
CAMPAIGN_VIEW_SINGLE_SHEET = meta_export.build(platforms=False, single_sheet=True)

# The synthetic export's one deliberate inconsistency, as in real Meta data: Lookalike 1%'s
# platform spend sums 0.22 below its campaign total.
SPEND_DRIFT_WARNING = "Platform rows do not add up to the campaign total for spend (largest gap 0.22) in: Lookalike 1%."

CONTRACT_FIELDS = {
    "campaign_name", "objective", "platform", "dimensions", "reach", "impressions", "frequency", "amount_spent",
    "result_type", "result_family", "cost_basis", "results", "cost_per_result", "ctr", "cpc",
    "link_clicks", "link_ctr", "link_cpc", "extra_metrics", "reporting_start", "reporting_end", "aggregated",
}


def _load(payload: bytes, **kwargs):
    return normalize_export(payload, "export.xlsx", **kwargs)


def _find(report, campaign: str, platform: str) -> UnifiedCampaignRow:
    matches = [r for r in report.rows if r.campaign_name == campaign and r.platform == platform]
    assert len(matches) == 1, (campaign, platform, matches)
    return matches[0]


def _csv(*lines: str) -> bytes:
    return ("\n".join(lines) + "\n").encode("utf-8")


HEADER = "Campaign name,Platform,Reach,Impressions,Frequency,Amount spent (USD),Result type,Cost per result,Results,CPC (all),Reporting starts,Reporting ends"


# --------------------------------------------------------------------------- Meta export layout

class TestPlatformViewExport:
    def test_parses_raw_sheet(self):
        report = _load(PLATFORM_VIEW)
        assert report.source_sheet == "Raw Data Report"
        assert report.account_name == ACCOUNT
        assert report.currency == "USD"
        assert report.clicks_source == "derived_from_cpc_all"
        assert report.warnings == [SPEND_DRIFT_WARNING]
        assert len(report.rows) == len(CAMPAIGNS) + meta_export.PLATFORM_ROW_COUNT
        assert sum(r.platform == "all" for r in report.rows) == len(CAMPAIGNS)

    def test_campaign_row_metrics(self):
        spring = campaign("Spring Launch")
        row = _find(_load(PLATFORM_VIEW), spring.name, "all")
        assert (row.reach, row.impressions, row.results) == (spring.reach, spring.impressions, spring.results)
        assert row.amount_spent == round2(spring.spend)
        assert row.result_type == CUSTOM_CONVERSION
        assert row.cost_per_result == round2(spring.spend / spring.results)
        assert row.frequency == round2(spring.impressions / spring.reach)
        assert row.ctr == round2(spring.clicks / spring.impressions * 100)  # clicks derived from spend / CPC (all)
        assert row.cpc == round2(spring.spend / spring.clicks)
        assert (row.reporting_start, row.reporting_end) == (START, END)

    def test_row_without_clicks_or_results_is_zero_guarded(self):
        row = _find(_load(PLATFORM_VIEW), "Spring Launch", "whatsapp")
        assert (row.results, row.cost_per_result, row.ctr, row.cpc) == (0, 0.0, 0.0, 0.0)
        assert row.result_type == ""
        assert row.amount_spent == 0.45

    def test_account_total_is_extracted_not_emitted(self):
        report = _load(PLATFORM_VIEW)
        total = report.account_total
        assert total is not None
        assert (total.reach, total.impressions, total.amount_spent) == (
            ACCOUNT_REACH, meta_export.TOTAL_IMPRESSIONS, round2(meta_export.TOTAL_SPEND),
        )
        assert total.result_type == "mixed"
        assert total.clicks == meta_export.TOTAL_CLICKS
        assert all(r.campaign_name for r in report.rows)

    def test_reach_is_not_additive(self):
        report = _load(PLATFORM_VIEW)
        summed = sum(r.reach for r in report.rows if r.platform == "all")
        assert summed > report.account_total.reach

    def test_formatted_sheet_forward_fill_matches_raw_sheet(self):
        raw = _load(PLATFORM_VIEW)
        formatted = _load(PLATFORM_VIEW, sheet="Formatted Report")
        assert formatted.warnings == raw.warnings
        key = lambda r: (r.campaign_name, r.platform)
        assert sorted(formatted.rows, key=key) == sorted(raw.rows, key=key)
        assert formatted.account_total == raw.account_total

    def test_totals_row_last_does_not_bind_to_last_campaign(self):
        last_campaign = CAMPAIGNS[-1]
        formatted = _load(PLATFORM_VIEW, sheet="Formatted Report")
        rows = [r for r in formatted.rows if r.campaign_name == last_campaign.name]
        assert len(rows) == 1 + len(last_campaign.rows)
        assert _find(formatted, last_campaign.name, "all").impressions == last_campaign.impressions

    def test_rows_match_the_contract_exactly(self):
        for row in _load(PLATFORM_VIEW).rows:
            assert set(row.model_dump()) == CONTRACT_FIELDS

    def test_frame_keeps_full_precision_clicks(self):
        spring = campaign("Spring Launch")
        frame = _load(PLATFORM_VIEW).frame
        parent = frame[(frame.campaign_name == spring.name) & (frame[PLATFORM_COLUMN] == "all")].iloc[0]
        assert parent.clicks == spring.clicks
        assert parent.ctr == pytest.approx(spring.clicks / spring.impressions * 100)


class TestCampaignOnlyExports:
    def test_two_sheet_campaign_export(self):
        report = _load(CAMPAIGN_VIEW)
        assert report.warnings == []
        assert len(report.rows) == len(CAMPAIGNS)
        assert {r.platform for r in report.rows} == {"all"}
        assert (report.account_total.reach, report.account_total.impressions) == (ACCOUNT_REACH, meta_export.TOTAL_IMPRESSIONS)

    def test_single_sheet_export_with_header_in_row_one(self):
        single = _load(CAMPAIGN_VIEW_SINGLE_SHEET)
        two_sheet = _load(CAMPAIGN_VIEW)
        assert single.rows == two_sheet.rows
        assert single.account_total == two_sheet.account_total
        assert single.account_name is None  # no title line above a row-1 header


# --------------------------------------------------------------------------- math guards

class TestMathGuards:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [(1.005, 1.01), (2.675, 2.68), (0.125, 0.13), (28.04340909, 28.04), (0.0, 0.0), (math.nan, 0.0), (math.inf, 0.0)],
    )
    def test_round2_is_half_up(self, value, expected):
        assert round2(value) == expected

    def test_safe_ratio_matches_safe_div_on_every_edge(self):
        cases = [(10, 2), (10, 0), (10, -5), (10, math.nan), (10, math.inf), (math.nan, 4), (math.inf, 4), (0, 0), (1e308, 1e-308)]
        for numerator, denominator in cases:
            expected = float(safe_div(pd.Series([numerator]), pd.Series([denominator])).iloc[0])
            assert safe_ratio(numerator, denominator) == expected, (numerator, denominator)

    def test_safe_div_guards_every_bad_denominator(self):
        numerator = pd.Series([10.0, 10.0, 10.0, 10.0, 10.0, math.nan])
        denominator = pd.Series([2.0, 0.0, -5.0, math.nan, math.inf, 4.0])
        assert safe_div(numerator, denominator).tolist() == [5.0, 0.0, 0.0, 0.0, 0.0, 0.0]

    def test_zero_denominators_output_zero(self):
        report = normalize_export(
            _csv(HEADER, "Zero Campaign,All,0,0,,12.50,,,,,2026-10-01,2026-10-26"), "zero.csv"
        )
        row = report.rows[0]
        assert (row.frequency, row.ctr, row.cpc, row.cost_per_result) == (0.0, 0.0, 0.0, 0.0)
        assert row.amount_spent == 12.5


# --------------------------------------------------------------------------- structure rules

class TestStructure:
    def test_metadata_rows_footnotes_and_grand_total_are_dropped(self):
        payload = _csv(
            "Northwind Studio,,Report Period: Oct 1 2026 - Oct 26 2026",
            "",
            HEADER,
            "Alpha,All,100,200,2,10,Lead,5,2,1,2026-10-01,2026-10-26",
            "Grand total,,100,200,2,10,mixed,,,1,2026-10-01,2026-10-26",
            "Data may vary from Ads Manager",
        )
        report = normalize_export(payload, "export.csv")
        assert [r.campaign_name for r in report.rows] == ["Alpha"]
        assert report.account_total is not None and report.account_total.reach == 100

    def test_child_rows_inherit_parent_campaign(self):
        payload = _csv(
            HEADER,
            "Alpha,All,100,300,3,30,Lead,15,2,1,2026-10-01,2026-10-26",
            ",instagram,80,200,2.5,20,Lead,10,2,1,2026-10-01,2026-10-26",
            ",facebook,30,100,3.33333333,10,,,,1,2026-10-01,2026-10-26",
        )
        report = normalize_export(payload, "nested.csv")
        assert [(r.campaign_name, r.platform) for r in report.rows] == [
            ("Alpha", "all"), ("Alpha", "instagram"), ("Alpha", "facebook")
        ]
        assert report.warnings == []

    def test_child_after_totals_row_is_rejected(self):
        payload = _csv(
            HEADER,
            "Alpha,All,100,200,2,10,Lead,5,2,1,2026-10-01,2026-10-26",
            ",,100,200,2,10,mixed,,,1,2026-10-01,2026-10-26",
            ",instagram,50,100,2,5,Lead,5,1,1,2026-10-01,2026-10-26",
        )
        with pytest.raises(NormalizationError, match="without a parent campaign"):
            normalize_export(payload, "orphan.csv")

    def test_child_without_any_parent_is_rejected(self):
        payload = _csv(HEADER, ",instagram,50,100,2,5,Lead,5,1,1,2026-10-01,2026-10-26")
        with pytest.raises(NormalizationError, match="without a parent campaign"):
            normalize_export(payload, "orphan.csv")

    def test_unrecognised_platform_maps_to_unknown_with_warning(self):
        payload = _csv(
            HEADER,
            "Alpha,All,100,200,2,10,Lead,5,2,1,2026-10-01,2026-10-26",
            ",messenger,100,200,2,10,Lead,5,2,1,2026-10-01,2026-10-26",
        )
        report = normalize_export(payload, "messenger.csv")
        assert report.rows[1].platform == "unknown"
        assert any("messenger" in warning for warning in report.warnings)

    def test_parent_child_mismatch_is_warned(self):
        payload = _csv(
            HEADER,
            "Alpha,All,100,999,9.99,10,Lead,5,2,1,2026-10-01,2026-10-26",
            ",instagram,100,200,2,10,Lead,5,2,1,2026-10-01,2026-10-26",
        )
        report = normalize_export(payload, "mismatch.csv")
        assert any("do not add up" in warning and "impressions" in warning for warning in report.warnings)

    def test_clicks_column_is_used_when_present(self):
        payload = _csv(
            "Campaign name,Reach,Impressions,Amount spent (EUR),Clicks (all),Reporting starts,Reporting ends",
            "Alpha,100,400,20,8,2026-10-01,2026-10-26",
        )
        report = normalize_export(payload, "clicks.csv")
        assert report.clicks_source == "column"
        assert report.currency == "EUR"
        assert (report.rows[0].ctr, report.rows[0].cpc) == (2.0, 2.5)

    def test_missing_click_data_is_warned_and_zeroed(self):
        payload = _csv(
            "Campaign name,Reach,Impressions,Amount spent (USD),Reporting starts,Reporting ends",
            "Alpha,100,400,20,2026-10-01,2026-10-26",
        )
        report = normalize_export(payload, "noclicks.csv")
        assert report.clicks_source == "unavailable"
        assert (report.rows[0].ctr, report.rows[0].cpc) == (0.0, 0.0)
        assert report.warnings


# --------------------------------------------------------------------------- rejection

class TestRejection:
    def test_missing_required_column(self):
        payload = _csv("Campaign name,Reach,Impressions", "Alpha,1,2")
        with pytest.raises(NormalizationError, match="Missing required column"):
            normalize_export(payload, "bad.csv")

    def test_non_numeric_metric(self):
        payload = _csv(HEADER, "Alpha,All,lots,200,2,10,Lead,5,2,1,2026-10-01,2026-10-26")
        with pytest.raises(NormalizationError, match="not numeric"):
            normalize_export(payload, "bad.csv")

    def test_negative_metric(self):
        payload = _csv(HEADER, "Alpha,All,-1,200,2,10,Lead,5,2,1,2026-10-01,2026-10-26")
        with pytest.raises(NormalizationError, match="non-negative"):
            normalize_export(payload, "bad.csv")

    def test_invalid_date(self):
        payload = _csv(HEADER, "Alpha,All,1,200,2,10,Lead,5,2,1,10/01/2026,2026-10-26")
        with pytest.raises(NormalizationError, match="YYYY-MM-DD"):
            normalize_export(payload, "bad.csv")

    def test_inverted_reporting_period(self):
        payload = _csv(HEADER, "Alpha,All,1,200,2,10,Lead,5,2,1,2026-10-27,2026-10-26")
        with pytest.raises(NormalizationError, match="starts after it ends"):
            normalize_export(payload, "bad.csv")

    def test_no_header(self):
        with pytest.raises(NormalizationError, match="header"):
            normalize_export(_csv("a,b,c", "1,2,3"), "bad.csv")

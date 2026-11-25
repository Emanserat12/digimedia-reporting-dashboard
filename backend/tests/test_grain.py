"""One time grain per campaign and breakdown slice: duplicates, nested periods, overlaps."""

from uuid import uuid4

import pytest

from app.api.v1.schemas import ReportQuery
from app.transformers.aggregator import build_report
from app.transformers.normalizer import NormalizationError, normalize_export
from tests.test_normalizer import _csv

HEADER = "Campaign name,Day,Reach,Impressions,Amount spent (USD),Clicks (all),Result type,Results,Reporting starts,Reporting ends"
DAYS = [
    ("2026-10-01", 100, 1000, 10.10, 20, 2),
    ("2026-10-02", 110, 1100, 11.20, 22, 1),
    ("2026-10-03", 120, 1200, 12.30, 24, 3),
]


def _daily(campaign: str = "Alpha", days=DAYS) -> list[str]:
    return [f"{campaign},{d},{reach},{imp},{spend},{clicks},Leads,{res},2026-10-01,2026-10-03" for d, reach, imp, spend, clicks, res in days]


def _total(campaign: str = "Alpha", impressions: int = 3300, spend: float = 33.60, clicks: int = 66, results: int = 6) -> str:
    # A period-total row: no Day value, so its period is the whole export range.
    return f"{campaign},,250,{impressions},{spend},{clicks},Leads,{results},2026-10-01,2026-10-03"


def _report(payload: bytes, **query):
    normalized = normalize_export(payload, "export.csv")
    return normalized, build_report(uuid4(), normalized, ReportQuery(**query))


class TestIndistinguishableRows:
    def test_identical_rows_are_kept_counted_and_flagged(self):
        # Without an ID column two identical rows may be two real ads (e.g. paused, all zeros),
        # so neither is dropped: dropping one would be a guess.
        rows = _daily()
        normalized, report = _report(_csv(HEADER, *rows, rows[0]))
        assert len(normalized.rows) == 4
        assert report.summary.impressions == 3300 + 1000
        warning = next(w for w in normalized.warnings if "share the same campaign" in w)
        assert "identical in every field" in warning
        assert "All are kept and counted" in warning

    def test_identical_daily_rows_make_coverage_unprovable(self):
        # Two rows for the same day mean the days can't be proven to tile the period exactly
        # once, so the period total is the reliable figure.
        rows = _daily()
        normalized, report = _report(_csv(HEADER, _total(), *rows, rows[0]))
        assert len(normalized.rows) == 1
        assert report.summary.impressions == 3300

    def test_same_period_with_different_numbers_is_kept_and_flagged(self):
        twin = "Alpha,2026-10-01,90,900,9.00,18,Leads,1,2026-10-01,2026-10-03"
        normalized, _ = _report(_csv(HEADER, *_daily(), twin))
        assert len(normalized.rows) == 4  # possibly two campaigns sharing a name: never merged by guess
        assert any("share the same campaign" in w for w in normalized.warnings)


class TestNestedPeriods:
    def test_complete_days_replace_the_period_total(self):
        normalized, report = _report(_csv(HEADER, _total(), *_daily()))
        assert [r.reporting_start for r in normalized.rows] == ["2026-10-01", "2026-10-02", "2026-10-03"]
        assert report.summary.impressions == 3300  # not 6,600: the total is not added to its days
        assert report.summary.amount_spent == 33.6
        assert report.granularity == "daily"
        assert any("Period totals were replaced" in w for w in normalized.warnings)
        assert not any("do not add up" in w for w in normalized.warnings)

    def test_date_filter_works_after_replacement(self):
        _, report = _report(_csv(HEADER, _total(), *_daily()), since="2026-10-02", until="2026-10-03")
        assert (report.summary.impressions, report.summary.amount_spent) == (2300, 23.5)

    def test_reconciliation_reports_a_real_gap(self):
        normalized, report = _report(_csv(HEADER, _total(impressions=3500, spend=40.00), *_daily()))
        assert report.summary.impressions == 3300  # the days are still the source
        gap = next(w for w in normalized.warnings if "do not add up" in w)
        assert "impressions 3,300.00 vs 3,500.00" in gap
        assert "spend 33.60 vs 40.00" in gap

    def test_cent_rounding_is_not_reported_as_a_gap(self):
        normalized, _ = _report(_csv(HEADER, _total(spend=33.61), *_daily()))
        assert not any("do not add up" in w for w in normalized.warnings)

    def test_incomplete_days_keep_the_period_total(self):
        normalized, report = _report(_csv(HEADER, _total(), *_daily(days=DAYS[:2])))
        assert len(normalized.rows) == 1
        assert normalized.rows[0].reporting_start == "2026-10-01" and normalized.rows[0].reporting_end == "2026-10-03"
        assert report.summary.impressions == 3300  # the total, not the 2,100 the two days hold
        assert any("do not cover every day" in w for w in normalized.warnings)

    def test_each_slice_is_resolved_on_its_own(self):
        payload = _csv(HEADER, _total(), *_daily(), _total("Beta"), *_daily("Beta", DAYS[:1]))
        normalized, report = _report(payload)
        alpha = [r for r in normalized.rows if r.campaign_name == "Alpha"]
        beta = [r for r in normalized.rows if r.campaign_name == "Beta"]
        assert len(alpha) == 3 and len(beta) == 1
        assert report.summary.impressions == 3300 + 3300

    def test_three_grains_keep_only_the_days(self):
        week = "Alpha,,240,3300,33.60,66,Leads,6,2026-10-01,2026-10-03"
        month = "Alpha,,260,3300,33.60,66,Leads,6,2026-09-28,2026-10-03"
        early = [f"Alpha,{d},50,0,0,0,Leads,0,2026-09-28,2026-10-03" for d in ("2026-09-28", "2026-09-29", "2026-09-30")]
        normalized, report = _report(_csv(HEADER, month, week, *early, *_daily()))
        assert len(normalized.rows) == 6
        assert report.summary.impressions == 3300

    def test_partial_overlap_is_rejected(self):
        first = "Alpha,,100,1000,10,20,Leads,2,2026-10-01,2026-10-02"
        second = "Alpha,,100,1000,10,20,Leads,2,2026-10-02,2026-10-03"
        with pytest.raises(NormalizationError, match="overlapping reporting periods"):
            normalize_export(_csv(HEADER, first, second), "export.csv")


class TestAccountTotals:
    def test_the_spanning_total_is_used(self):
        daily_totals = [f",{d},999,{imp},{spend},{clicks},mixed,,2026-10-01,2026-10-03" for d, _, imp, spend, clicks, _ in DAYS]
        period_total = ",,280,3300,33.60,66,mixed,,2026-10-01,2026-10-03"
        normalized, report = _report(_csv(HEADER, *_daily(), *daily_totals, period_total))
        assert normalized.account_total is not None
        assert normalized.account_total.reach == 280
        assert report.summary.reach == 280

    def test_totals_that_do_not_nest_are_not_used(self):
        a = ",,100,1000,10,20,mixed,,2026-10-01,2026-10-02"
        b = ",,100,1000,10,20,mixed,,2026-10-02,2026-10-03"
        normalized, _ = _report(_csv(HEADER, *_daily(), a, b))
        assert normalized.account_total is None
        assert any("none spans the others" in w for w in normalized.warnings)

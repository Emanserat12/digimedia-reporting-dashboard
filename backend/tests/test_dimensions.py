"""Objectives, result families and breakdown dimensions, on synthetic exports."""

from uuid import uuid4

import pytest

from app.api.v1.schemas import ReportQuery
from app.transformers.aggregator import QueryError, build_report, describe_dataset
from app.transformers.normalizer import normalize_export
from tests.test_api import UPLOAD, _client, _report_url
from tests.test_normalizer import _csv

PERIOD = "2026-10-01,2026-10-26"
OBJECTIVES = _csv(
    "Campaign name,Objective,Reach,Impressions,Amount spent (USD),Result type,Results,Cost per result,CPC (all),Reporting starts,Reporting ends",
    f"Traffic camp,Traffic,1000,3000,30,Link clicks,60,0.5,0.5,{PERIOD}",
    f"Landing camp,Traffic,500,1000,20,Landing page views,40,0.5,0.5,{PERIOD}",
    f"Lead camp,Leads,800,2000,40,Leads,8,5,0.5,{PERIOD}",
    f"Awareness A,Awareness,5000,9000,20,Reach,5000,4,0.5,{PERIOD}",
    f"Awareness B,Awareness,3000,6000,15,Reach,3000,5,0.5,{PERIOD}",
    f"Sales camp,Sales,900,2500,50,Website purchases,5,10,0.5,{PERIOD}",
    f"Order camp,Sales,600,1500,30,OrderConfirmed,3,10,0.5,{PERIOD}",
    f"Custom camp,Sales,100,300,5,QuoteRequested,1,5,0.5,{PERIOD}",
    f"Multi camp,Sales,700,1500,25,mixed,,,0.5,{PERIOD}",
)

AGE_HEADER = "Campaign name,Age,Reach,Impressions,Amount spent (USD),Result type,Results,CPC (all),Reporting starts,Reporting ends"
AGE_NESTED = _csv(
    AGE_HEADER,
    f"Alpha,All,1100,3000,30,Leads,6,0.5,{PERIOD}",
    f",18-24,400,1000,10,Leads,2,0.5,{PERIOD}",
    f",25-34,500,1500,15,Leads,3,0.5,{PERIOD}",
    f",35-44,300,500,5,Leads,1,0.5,{PERIOD}",
    f",,1100,3000,30,Leads,6,0.5,{PERIOD}",
)
AGE_FLAT = _csv(
    AGE_HEADER,
    f"Alpha,18-24,400,1000,10,Leads,2,0.5,{PERIOD}",
    f"Alpha,25-34,500,1500,15,Leads,3,0.5,{PERIOD}",
    f"Beta,18-24,200,800,8,Leads,1,0.5,{PERIOD}",
)
PLATFORM_AGE = _csv(
    "Campaign name,Platform,Age,Reach,Impressions,Amount spent (USD),Result type,Results,CPC (all),Reporting starts,Reporting ends",
    f"Alpha,All,All,1000,3000,30,Leads,6,0.5,{PERIOD}",
    f",instagram,18-24,400,1000,10,Leads,2,0.5,{PERIOD}",
    f",instagram,25-34,300,1000,10,Leads,2,0.5,{PERIOD}",
    f",facebook,18-24,300,1000,10,Leads,2,0.5,{PERIOD}",
)


def _report(payload: bytes, **query):
    normalized = normalize_export(payload, "export.csv")
    return normalized, build_report(uuid4(), normalized, ReportQuery(**query))


# --------------------------------------------------------------------------- objectives

class TestResultFamilies:
    def test_each_type_is_classified(self):
        normalized, _ = _report(OBJECTIVES)
        families = {r.campaign_name: (r.result_family, r.cost_basis) for r in normalized.rows}
        assert families["Traffic camp"] == ("traffic", "result")
        assert families["Lead camp"] == ("lead", "result")
        assert families["Awareness A"] == ("awareness", "thousand")
        assert families["Sales camp"] == ("purchase", "result")
        assert families["Order camp"] == ("purchase", "result")  # custom conversion, mapped in conftest.py
        assert families["Custom camp"] == ("other", "result")
        assert families["Multi camp"] == ("none", "result")

    def test_awareness_cost_is_per_thousand_like_meta(self):
        normalized, _ = _report(OBJECTIVES)
        awareness = next(r for r in normalized.rows if r.campaign_name == "Awareness A")
        assert awareness.cost_per_result == 4.0  # $20 / 5,000 people x 1,000
        assert not any("cost_per_result differs" in w for w in normalized.warnings)

    def test_people_reached_is_not_summed_across_campaigns(self):
        _, report = _report(OBJECTIVES)
        reach = next(t for t in report.summary.results if t.result_type == "Reach")
        assert (reach.results, reach.cost_per_result, reach.additive) == (None, None, False)
        assert reach.amount_spent == 35.0

    def test_purchase_types_sum_within_the_family(self):
        _, report = _report(OBJECTIVES)
        purchase = next(f for f in report.summary.families if f.family == "purchase")
        assert purchase.result_types == ["OrderConfirmed", "Website purchases"]
        assert (purchase.results, purchase.cost_per_result) == (8.0, 10.0)

    def test_traffic_types_count_different_units(self):
        _, report = _report(OBJECTIVES)
        traffic = next(f for f in report.summary.families if f.family == "traffic")
        assert traffic.results is None
        assert {t.result_type: t.results for t in report.summary.results if t.family == "traffic"} == {
            "Landing page views": 40.0, "Link clicks": 60.0,
        }

    def test_mixed_is_not_a_result_type(self):
        _, report = _report(OBJECTIVES)
        assert "mixed" not in {t.result_type for t in report.summary.results}
        assert report.summary.primary_family == "purchase"  # most spend among typed rows

    def test_unmapped_custom_conversion_is_warned(self):
        normalized, _ = _report(OBJECTIVES)
        assert any("QuoteRequested" in w and "result_types.json" in w for w in normalized.warnings)

    def test_family_and_objective_filters(self):
        _, by_family = _report(OBJECTIVES, family=["lead"])
        assert [r.campaign_name for r in by_family.rows] == ["Lead camp"]
        _, by_objective = _report(OBJECTIVES, objective=["Awareness"])
        assert {r.campaign_name for r in by_objective.rows} == {"Awareness A", "Awareness B"}


# --------------------------------------------------------------------------- dimensions

class TestBreakdownLevels:
    def test_nested_age_rows_are_kept(self):
        normalized, report = _report(AGE_NESTED)
        assert len(normalized.rows) == 4
        assert [d.key for d in normalized.dimensions] == ["age"]
        assert normalized.account_total is not None
        assert [r.dimensions for r in report.rows] == [{}]  # campaign view uses the parent row
        assert report.rows[0].reach == 1100

    def test_age_breakdown(self):
        _, report = _report(AGE_NESTED, breakdown=["age"])
        assert [(r.dimensions["age"], r.impressions) for r in report.rows] == [("25-34", 1500), ("18-24", 1000), ("35-44", 500)]
        assert [t.label for t in report.breakdown_totals] == ["25-34", "18-24", "35-44"]

    def test_flat_export_without_totals_rolls_up_to_campaigns(self):
        _, report = _report(AGE_FLAT)
        alpha = next(r for r in report.rows if r.campaign_name == "Alpha")
        assert (alpha.impressions, alpha.amount_spent, alpha.results) == (2500, 25.0, 5.0)
        assert (alpha.reach, alpha.frequency, alpha.aggregated) == (None, None, True)
        beta = next(r for r in report.rows if r.campaign_name == "Beta")
        assert (beta.reach, beta.aggregated) == (200, False)  # a single source row keeps its reach

    def test_filter_on_a_dimension_that_is_not_the_breakdown(self):
        _, report = _report(AGE_FLAT, filter=["age:18-24"])
        assert {(r.campaign_name, r.impressions, r.reach) for r in report.rows} == {("Alpha", 1000, 400), ("Beta", 800, 200)}
        assert report.summary.reach is None  # two rows: unique people do not add up

    def test_missing_level_is_rolled_up_from_the_finer_one(self):
        _, report = _report(PLATFORM_AGE, breakdown=["age"])
        assert [(r.dimensions["age"], r.impressions, r.aggregated) for r in report.rows] == [
            ("18-24", 2000, True), ("25-34", 1000, False),
        ]

    def test_two_breakdowns_together(self):
        _, report = _report(PLATFORM_AGE, breakdown=["publisher_platform", "age"])
        assert {(r.platform, r.dimensions["age"]) for r in report.rows} == {
            ("instagram", "18-24"), ("instagram", "25-34"), ("facebook", "18-24"),
        }

    def test_ad_level_export(self):
        payload = _csv(
            "Campaign name,Ad set name,Ad name,Reach,Impressions,Amount spent (USD),Result type,Results,CPC (all),Reporting starts,Reporting ends",
            f"Alpha,Set 1,Video 8,300,800,8,Leads,1,0.5,{PERIOD}",
            f"Alpha,Set 1,Video 9,350,900,9,Leads,2,0.5,{PERIOD}",
            f"Alpha,Set 2,Ad 1,200,600,6,Leads,1,0.5,{PERIOD}",
        )
        normalized, campaign_view = _report(payload)
        assert [d.key for d in normalized.dimensions] == ["adset_name", "ad_name"]
        assert normalized.warnings == []
        assert campaign_view.rows[0].impressions == 2300
        _, by_adset = _report(payload, breakdown=["adset_name"])
        assert [(r.dimensions["adset_name"], r.results) for r in by_adset.rows] == [("Set 1", 3.0), ("Set 2", 1.0)]


class TestRollupRules:
    """Campaign view of a flat Age export with no campaign rows: every campaign is rolled up."""

    HEADER = "Campaign name,Age,Reach,Impressions,Amount spent (USD),Clicks (all),Link clicks,Purchases conversion value,Result type,Results,Reporting starts,Reporting ends"

    def _campaign(self, *rows: str):
        _, report = _report(_csv(self.HEADER, *rows))
        assert len(report.rows) == 1
        return report.rows[0]

    def test_two_purchase_types_sum_inside_the_family(self):
        row = self._campaign(
            f"Alpha,18-24,100,1000,30,40,20,90,Website purchases,2,{PERIOD}",
            f"Alpha,25-34,200,3000,50,60,30,60,OrderConfirmed,3,{PERIOD}",
        )
        assert (row.result_type, row.result_family, row.results, row.cost_per_result) == ("mixed", "purchase", 5.0, 16.0)
        assert (row.reach, row.frequency, row.aggregated) == (None, None, True)
        assert (row.impressions, row.amount_spent, row.ctr, row.cpc) == (4000, 80.0, 2.5, 0.8)
        assert (row.link_clicks, row.link_ctr, row.link_cpc) == (50, 1.25, 1.6)
        assert row.extra_metrics["purchase_value"] == 150.0
        assert row.extra_metrics["purchase_roas"] == 1.88  # 150 / 80, recomputed, not summed

    def test_types_from_different_families_are_not_summed(self):
        row = self._campaign(
            f"Alpha,18-24,100,1000,30,40,20,0,Leads,2,{PERIOD}",
            f"Alpha,25-34,200,3000,50,60,30,0,Link clicks,30,{PERIOD}",
        )
        assert (row.result_type, row.result_family, row.results, row.cost_per_result) == ("mixed", "none", None, None)

    def test_people_reached_is_not_summed_in_a_roll_up(self):
        row = self._campaign(
            f"Alpha,18-24,100,1000,30,40,20,0,Reach,100,{PERIOD}",
            f"Alpha,25-34,200,3000,50,60,30,0,Reach,200,{PERIOD}",
        )
        assert (row.result_type, row.results, row.cost_per_result) == ("Reach", None, None)

    def test_one_type_with_blank_rows_keeps_its_total(self):
        row = self._campaign(
            f"Alpha,18-24,100,1000,30,40,20,0,Leads,4,{PERIOD}",
            f"Alpha,25-34,200,3000,50,60,30,0,,,{PERIOD}",
        )
        assert (row.result_type, row.result_family, row.results, row.cost_per_result) == ("Leads", "lead", 4.0, 20.0)

    def test_a_single_source_row_keeps_its_reach(self):
        row = self._campaign(f"Alpha,18-24,100,1000,30,40,20,0,Leads,4,{PERIOD}")
        assert (row.reach, row.frequency, row.aggregated) == (100, 10.0, False)


class TestExtraColumns:
    def test_unknown_text_column_becomes_a_breakdown_and_numbers_are_ignored(self):
        payload = _csv(
            'Campaign name,Audience,"CPM (cost per 1,000 impressions)",Reach,Impressions,Amount spent (USD),Reporting starts,Reporting ends',
            f"Alpha,Lookalike 1%,10.5,100,1000,10,{PERIOD}",
            f"Alpha,Retargeting,12.0,50,500,6,{PERIOD}",
        )
        normalized, report = _report(payload, breakdown=["audience"])
        assert [(d.key, d.label) for d in normalized.dimensions] == [("audience", "Audience")]
        assert any("'Audience'" in w for w in normalized.warnings)
        assert [r.dimensions["audience"] for r in report.rows] == ["Lookalike 1%", "Retargeting"]

    def test_link_clicks_and_purchase_value(self):
        payload = _csv(
            "Campaign name,Reach,Impressions,Amount spent (USD),Clicks (all),Link clicks,Purchases,Purchases conversion value,Reporting starts,Reporting ends",
            f"Alpha,100,1000,20,50,25,2,90,{PERIOD}",
            f"Beta,100,1000,30,40,15,1,30,{PERIOD}",
        )
        normalized, report = _report(payload)
        alpha = next(r for r in normalized.rows if r.campaign_name == "Alpha")
        assert (alpha.link_clicks, alpha.link_ctr, alpha.link_cpc) == (25, 2.5, 0.8)
        assert alpha.extra_metrics == {"purchases": 2.0, "purchase_value": 90.0, "purchase_roas": 4.5}
        assert (report.summary.link_clicks, report.summary.link_ctr) == (40, 2.0)
        assert report.summary.extra_metrics == {"purchases": 3.0, "purchase_value": 120.0, "purchase_roas": 2.4}

    def test_day_breakdown_gives_a_daily_series(self):
        payload = _csv(
            "Campaign name,Day,Reach,Impressions,Amount spent (USD),Reporting starts,Reporting ends",
            f"Alpha,2026-10-01,100,1000,10,{PERIOD}",
            f"Alpha,2026-10-02,120,1200,12,{PERIOD}",
        )
        _, report = _report(payload)
        assert report.granularity == "daily"
        assert [(p.start, p.amount_spent) for p in report.timeseries] == [("2026-10-01", 10.0), ("2026-10-02", 12.0)]


class TestQueryValidation:
    def test_unknown_breakdown(self):
        normalized = normalize_export(AGE_NESTED, "export.csv")
        with pytest.raises(QueryError, match="no 'gender' breakdown"):
            build_report(uuid4(), normalized, ReportQuery(breakdown=["gender"]))

    def test_unknown_filter_value(self):
        normalized = normalize_export(AGE_NESTED, "export.csv")
        with pytest.raises(QueryError, match="Unknown age value"):
            build_report(uuid4(), normalized, ReportQuery(filter=["age:99+"]))

    def test_dataset_lists_dimensions_and_families(self):
        normalized = normalize_export(OBJECTIVES, "export.csv")
        info = describe_dataset(uuid4(), normalized, 0)
        assert info.objectives == ["Awareness", "Leads", "Sales", "Traffic"]
        assert info.families == ["awareness", "lead", "other", "purchase", "traffic"]

    @pytest.mark.parametrize(
        "params",
        [
            {"breakdown": "../etc"},
            {"filter": "age"},
            {"filter": "Age:18-24"},
            {"breakdown": ["age", "age"]},
            {"family": "unicorn"},
        ],
    )
    def test_api_rejects_malformed_parameters(self, params):
        client = _client()
        dataset_id = client.post(UPLOAD, files={"file": ("age.csv", AGE_NESTED, "text/csv")}).json()["dataset"]["dataset_id"]
        assert client.get(_report_url(dataset_id), params=params).status_code == 422

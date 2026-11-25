"""End-to-end tests for /api/v1/reporting through the real app factory."""

import tempfile

import pytest
import starlette.formparsers
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.transformers.normalizer import round2
from tests import meta_export
from tests.meta_export import ACCOUNT, ACCOUNT_REACH, CAMPAIGNS, CUSTOM_CONVERSION, END, START, campaign
from tests.test_normalizer import CAMPAIGN_VIEW_SINGLE_SHEET, HEADER, PLATFORM_VIEW, _csv

UPLOAD = "/api/v1/reporting/upload"

NESTED_CSV = _csv(
    HEADER,
    "Alpha,All,100,300,3,30,Lead,15,2,1,2026-10-01,2026-10-26",
    ",instagram,80,200,2.5,20,Lead,10,2,1,2026-10-01,2026-10-26",
    ",facebook,30,100,3.33333333,10,,,,1,2026-10-01,2026-10-26",
    "Beta,All,50,100,2,5,Lead,5,1,0.5,2026-10-01,2026-10-26",
    ",instagram,50,100,2,5,Lead,5,1,0.5,2026-10-01,2026-10-26",
    ",,140,400,2.85714286,35,mixed,,,0.875,2026-10-01,2026-10-26",
)


def _client(**overrides) -> TestClient:
    return TestClient(create_app(Settings(**overrides)))


def _upload(client: TestClient, payload: bytes, filename: str, params: dict | None = None):
    return client.post(UPLOAD, files={"file": (filename, payload, "application/octet-stream")}, params=params)


def _report_url(dataset_id: str) -> str:
    return f"/api/v1/reporting/datasets/{dataset_id}/report"


def _platform_rows(platform: str):
    return [row for c in CAMPAIGNS for row in c.rows if row.platform == platform]


# --------------------------------------------------------------------------- Meta export layout

class TestMetaLayoutExport:
    @pytest.fixture
    def uploaded(self):
        client = _client()
        response = _upload(client, PLATFORM_VIEW, "export.xlsx")
        assert response.status_code == 201, response.text
        return client, response.json()

    def test_dataset_description(self, uploaded):
        _, body = uploaded
        dataset = body["dataset"]
        assert dataset["schema_version"] == 2
        assert dataset["account_name"] == ACCOUNT
        assert dataset["source_sheet"] == "Raw Data Report"
        assert dataset["currency"] == "USD"
        assert dataset["row_count"] == len(CAMPAIGNS) + meta_export.PLATFORM_ROW_COUNT
        assert dataset["campaigns"] == sorted(c.name for c in CAMPAIGNS)
        assert dataset["breakdowns"] == ["publisher_platform"]
        assert dataset["families"] == ["purchase"]  # the custom conversion, mapped in conftest.py
        assert dataset["result_types"] == [
            {"result_type": CUSTOM_CONVERSION, "family": "purchase", "cost_basis": "result", "additive": True}
        ]
        assert (dataset["reporting_start"], dataset["reporting_end"]) == (START, END)
        assert dataset["account_total"]["reach"] == ACCOUNT_REACH
        assert len(dataset["warnings"]) == 1

    def test_default_view_is_campaign_level_and_matches_account_total(self, uploaded):
        _, body = uploaded
        report = body["report"]
        assert len(report["rows"]) == len(CAMPAIGNS)
        assert {row["platform"] for row in report["rows"]} == {"all"}
        assert report["rows"][0]["campaign_name"] == max(CAMPAIGNS, key=lambda c: c.spend).name  # highest spend first
        summary = report["summary"]
        spend, clicks, results = round2(meta_export.TOTAL_SPEND), meta_export.TOTAL_CLICKS, meta_export.TOTAL_RESULTS
        assert summary["amount_spent"] == spend
        assert summary["impressions"] == meta_export.TOTAL_IMPRESSIONS
        assert summary["clicks"] == clicks
        assert summary["ctr"] == round2(clicks / meta_export.TOTAL_IMPRESSIONS * 100)
        assert (summary["reach"], summary["reach_basis"]) == (ACCOUNT_REACH, "account_total")
        assert summary["frequency"] == round2(meta_export.TOTAL_IMPRESSIONS / ACCOUNT_REACH)
        assert summary["results"] == [{
            "result_type": CUSTOM_CONVERSION, "family": "purchase", "cost_basis": "result", "additive": True,
            "results": results, "cost_per_result": round2(spend / results), "amount_spent": spend,
        }]
        assert summary["primary_family"] == "purchase"
        assert [(f["family"], f["results"]) for f in summary["families"]] == [("purchase", results)]
        assert report["granularity"] == "period"
        assert len(report["timeseries"]) == 1

    def test_platform_breakdown(self, uploaded):
        client, body = uploaded
        response = client.get(_report_url(body["dataset"]["dataset_id"]), params={"breakdown": "publisher_platform"})
        assert response.status_code == 200
        report = response.json()
        assert len(report["rows"]) == meta_export.PLATFORM_ROW_COUNT
        assert "all" not in {row["platform"] for row in report["rows"]}
        instagram = next(t for t in report["breakdown_totals"] if t["values"] == {"publisher_platform": "instagram"})
        assert instagram["metrics"]["impressions"] == sum(r.impressions for r in _platform_rows("instagram"))
        assert instagram["metrics"]["reach"] is None  # several campaigns: reach is not additive
        assert report["summary"]["reach_basis"] == "unavailable"

    def test_platform_filter(self, uploaded):
        client, body = uploaded
        response = client.get(
            _report_url(body["dataset"]["dataset_id"]),
            params={"breakdown": "publisher_platform", "filter": ["publisher_platform:threads", "publisher_platform:whatsapp"]},
        )
        assert {row["platform"] for row in response.json()["rows"]} == {"threads", "whatsapp"}

    def test_platform_filter_without_breakdown_rolls_up_to_campaigns(self, uploaded):
        client, body = uploaded
        response = client.get(_report_url(body["dataset"]["dataset_id"]), params={"filter": "publisher_platform:instagram"})
        report = response.json()
        instagram = _platform_rows("instagram")
        assert len(report["rows"]) == len(instagram)
        assert {row["platform"] for row in report["rows"]} == {"all"}
        spring = next(row for row in report["rows"] if row["campaign_name"] == "Spring Launch")
        spring_instagram = next(r for r in campaign("Spring Launch").rows if r.platform == "instagram")
        assert spring["impressions"] == spring_instagram.impressions  # its Instagram row, still a single source row
        assert spring["reach"] == spring_instagram.reach
        assert report["summary"]["amount_spent"] == round2(sum(r.spend for r in instagram))

    def test_single_campaign_reports_its_own_reach(self, uploaded):
        client, body = uploaded
        retargeting = campaign("Retargeting 30d")
        response = client.get(_report_url(body["dataset"]["dataset_id"]), params={"campaign": retargeting.name})
        summary = response.json()["summary"]
        assert (summary["reach"], summary["reach_basis"]) == (retargeting.reach, "single_row")
        assert summary["amount_spent"] == round2(retargeting.spend)

    def test_campaign_names_with_symbols_filter_by_exact_match(self):
        client = _client()
        dataset_id = _upload(client, PLATFORM_VIEW, "export.xlsx").json()["dataset"]["dataset_id"]
        response = client.get(_report_url(dataset_id), params={"campaign": "Lookalike 1%"})
        assert response.status_code == 200
        assert [row["campaign_name"] for row in response.json()["rows"]] == ["Lookalike 1%"]

    def test_date_range_outside_the_period_returns_nothing(self, uploaded):
        client, body = uploaded
        response = client.get(_report_url(body["dataset"]["dataset_id"]), params={"since": "2026-03-05"})
        report = response.json()
        assert report["rows"] == []
        assert report["summary"]["amount_spent"] == 0.0
        assert report["timeseries"] == []

    def test_dataset_lookup(self, uploaded):
        client, body = uploaded
        response = client.get(f"/api/v1/reporting/datasets/{body['dataset']['dataset_id']}")
        assert response.status_code == 200
        assert response.json()["row_count"] == len(CAMPAIGNS) + meta_export.PLATFORM_ROW_COUNT

    def test_upload_never_writes_to_disk(self, monkeypatch):
        def refuse(*_args, **_kwargs):
            raise AssertionError("an upload touched the disk")

        for name in ("SpooledTemporaryFile", "TemporaryFile", "NamedTemporaryFile", "mkstemp", "mkdtemp"):
            monkeypatch.setattr(tempfile, name, refuse)
        monkeypatch.setattr(starlette.formparsers, "SpooledTemporaryFile", refuse)

        response = _upload(_client(), CAMPAIGN_VIEW_SINGLE_SHEET, "export.xlsx")
        assert response.status_code == 201, response.text


# --------------------------------------------------------------------------- query validation

class TestQueryValidation:
    @pytest.fixture
    def dataset(self):
        client = _client()
        response = _upload(client, NESTED_CSV, "nested.csv")
        assert response.status_code == 201, response.text
        return client, response.json()["dataset"]["dataset_id"]

    def test_campaign_view_on_synthetic_data(self, dataset):
        client, dataset_id = dataset
        report = client.get(_report_url(dataset_id), params={"sort": "amount_spent", "order": "asc"}).json()
        assert [row["campaign_name"] for row in report["rows"]] == ["Beta", "Alpha"]
        assert report["summary"]["reach"] == 140

    @pytest.mark.parametrize(
        "params",
        [
            {"platform": "instagram"},  # platform filter without a platform breakdown
            {"breakdown": "region"},
            {"sort": "campaign_name; DROP"},
            {"since": "2026-10-10", "until": "2026-10-01"},
            {"since": "../../etc/passwd"},
            {"unexpected": "1"},
        ],
    )
    def test_rejects_invalid_parameters(self, dataset, params):
        client, dataset_id = dataset
        assert client.get(_report_url(dataset_id), params=params).status_code == 422

    def test_rejects_unknown_campaign(self, dataset):
        client, dataset_id = dataset
        response = client.get(_report_url(dataset_id), params={"campaign": "Gamma"})
        assert response.status_code == 422
        assert "Unknown campaign" in response.json()["detail"]

    def test_unknown_dataset_is_gone(self, dataset):
        client, _ = dataset
        assert client.get(_report_url("00000000-0000-4000-8000-000000000000")).status_code == 410

    def test_malformed_dataset_id(self, dataset):
        client, _ = dataset
        assert client.get(_report_url("..%2F..%2Fsecrets")).status_code in (404, 422)

    def test_invalid_query_on_upload_stores_nothing(self):
        client = _client()
        response = _upload(client, NESTED_CSV, "nested.csv", params={"campaign": "Gamma"})
        assert response.status_code == 422
        assert len(client.app.state.datasets) == 0


# --------------------------------------------------------------------------- upload rejection

class TestUploadRejection:
    def test_rejects_non_multipart_body(self):
        response = _client().post(UPLOAD, content=NESTED_CSV, headers={"content-type": "text/csv"})
        assert response.status_code == 400

    def test_rejects_wrong_field_name(self):
        response = _client().post(UPLOAD, files={"upload": ("nested.csv", NESTED_CSV, "text/csv")})
        assert response.status_code == 400
        assert "file" in response.json()["detail"]

    def test_rejects_two_files(self):
        files = [("file", ("a.csv", NESTED_CSV, "text/csv")), ("file", ("b.csv", NESTED_CSV, "text/csv"))]
        assert _client().post(UPLOAD, files=files).status_code == 400

    def test_rejects_disguised_binary(self):
        response = _upload(_client(), b"%PDF-1.7 not a report", "report.csv")
        assert response.status_code == 400
        assert "PDF" in response.json()["detail"]

    def test_unparseable_export_is_unprocessable(self):
        response = _upload(_client(), _csv("a,b", "1,2"), "report.csv")
        assert response.status_code == 422

    def test_oversized_content_length_is_rejected_before_reading(self):
        response = _upload(_client(max_upload_bytes=1_000), b"x" * 200_000, "big.csv")
        assert response.status_code == 413

    def test_oversized_chunked_body_is_rejected_while_streaming(self):
        def chunks():
            yield b"--b\r\nContent-Disposition: form-data; name=\"file\"; filename=\"big.csv\"\r\n\r\n"
            for _ in range(20):
                yield b"x" * 10_000

        response = _client(max_upload_bytes=1_000).post(
            UPLOAD, content=chunks(), headers={"content-type": "multipart/form-data; boundary=b"}
        )
        assert response.status_code == 413

    def test_file_over_cap_inside_allowed_body_is_rejected(self):
        response = _upload(_client(max_upload_bytes=1_000), b"Campaign name\n" + b"x" * 5_000, "big.csv")
        assert response.status_code == 413

    def test_upload_rate_limit(self):
        client = _client(upload_rate_limit_per_minute=2)
        assert _upload(client, NESTED_CSV, "nested.csv").status_code == 201
        assert _upload(client, NESTED_CSV, "nested.csv").status_code == 201
        blocked = _upload(client, NESTED_CSV, "nested.csv")
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1

    def test_cors_allows_the_dev_frontend(self):
        response = _client().options(
            UPLOAD, headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"}
        )
        assert response.headers["access-control-allow-origin"] == "http://localhost:5173"

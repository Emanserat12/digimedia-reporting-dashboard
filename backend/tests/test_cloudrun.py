"""The single-container Cloud Run setup: the API serves the dashboard, sets the browser security
headers itself, and keys per-visitor limits on the user Identity-Aware Proxy signed in."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from tests.test_api import NESTED_CSV, UPLOAD

IAP = "x-goog-authenticated-user-email"


@pytest.fixture
def dashboard(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>Dashboard</title>", encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
    return tmp_path


def _client(**settings) -> TestClient:
    return TestClient(create_app(Settings(**settings)))


def _upload(client: TestClient, user: str | None = None):
    headers = {IAP: f"accounts.google.com:{user}"} if user else {}
    response = client.post(UPLOAD, files={"file": ("export.csv", NESTED_CSV, "text/csv")}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["dataset"]["dataset_id"]


def _report(client: TestClient, dataset_id: str, user: str | None = None) -> int:
    headers = {IAP: f"accounts.google.com:{user}"} if user else {}
    return client.post(f"/api/v1/reporting/datasets/{dataset_id}/report", json={}, headers=headers).status_code


class TestServesTheDashboard:
    def test_page_and_api_share_one_address(self, dashboard):
        client = _client(static_dir=str(dashboard))
        page = client.get("/")
        assert page.status_code == 200 and "Dashboard" in page.text
        assert client.get("/api/health").json()["status"] == "ok"

    def test_page_is_revalidated_and_assets_cached_for_good(self, dashboard):
        client = _client(static_dir=str(dashboard))
        assert client.get("/").headers["cache-control"] == "no-cache"
        assert client.get("/assets/index-abc123.js").headers["cache-control"] == "public, max-age=31536000, immutable"
        assert client.get("/api/health").headers["cache-control"] == "no-store"

    def test_docs_stay_hidden_in_production(self, dashboard):
        client = _client(static_dir=str(dashboard), environment="production")
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404

    @pytest.mark.parametrize("path", ["/../app/main.py", "/%2e%2e/%2e%2e/etc/passwd", "/assets/../../index.html.bak"])
    def test_nothing_outside_the_dashboard_folder_is_served(self, dashboard, path):
        assert _client(static_dir=str(dashboard)).get(path).status_code == 404

    def test_a_folder_without_the_dashboard_is_refused_at_startup(self, tmp_path):
        with pytest.raises(RuntimeError, match="index.html"):
            create_app(Settings(static_dir=str(tmp_path)))


class TestSecurityHeaders:
    @pytest.mark.parametrize("path", ["/", "/api/health", "/api/v1/reporting/datasets/missing"])
    def test_every_response_carries_them(self, dashboard, path):
        headers = _client(static_dir=str(dashboard)).get(path).headers
        assert "script-src 'self'" in headers["content-security-policy"]
        assert "frame-ancestors 'none'" in headers["content-security-policy"]
        assert headers["x-frame-options"] == "DENY"
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["referrer-policy"] == "no-referrer"
        assert headers["strict-transport-security"].startswith("max-age=31536000")
        assert headers["cross-origin-opener-policy"] == "same-origin"
        assert headers["x-robots-tag"] == "noindex, nofollow"

    def test_refusals_carry_them_too(self):
        response = _client(cors_origins=[]).post(UPLOAD, headers={"sec-fetch-site": "cross-site"})
        assert response.status_code == 403
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["cache-control"] == "no-store"


class TestIdentityAwareProxyUsers:
    def test_each_signed_in_user_has_their_own_report_slots(self):
        client = _client(trust_iap_headers=True)
        first, *_ = [_upload(client, "ana@digimediagrow.com") for _ in range(4)]  # cap is 3 per user
        other = _upload(client, "ben@digimediagrow.com")
        assert _report(client, first, "ana@digimediagrow.com") == 410
        assert _report(client, other, "ben@digimediagrow.com") == 200

    def test_the_header_is_ignored_unless_iap_is_trusted(self):
        client = _client(trust_iap_headers=False)
        first = _upload(client, "ana@digimediagrow.com")
        for _ in range(3):
            _upload(client, "ben@digimediagrow.com")  # same connecting address: same slots
        assert _report(client, first) == 410

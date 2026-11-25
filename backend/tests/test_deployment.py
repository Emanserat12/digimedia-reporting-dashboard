"""Production protections: Netlify's signed proxy, per-client limits, hidden docs, server-side config,
browser isolation."""

import base64
import hashlib
import hmac
import json
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.dataset_store import DatasetStore
from app.core.security import verify_netlify_signature
from app.main import create_app
from app.transformers import result_types
from app.transformers.result_types import custom_conversions as real_custom_conversions
from tests.test_api import NESTED_CSV, UPLOAD

SECRET = "test-signing-secret"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def sign(payload: dict, secret: str = SECRET, alg: str = "HS256") -> str:
    """A token shaped like Netlify's x-nf-sign header."""
    head = _b64(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    body = _b64(json.dumps(payload).encode())
    signature = _b64(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{signature}"


def valid_payload(**overrides) -> dict:
    return {"iss": "netlify", "exp": int(time.time()) + 60, "site_url": "https://example.netlify.app", **overrides}


def _signed_client(**settings) -> TestClient:
    return TestClient(create_app(Settings(netlify_signing_secret=SECRET, **settings)))


def _headers(ip: str | None = None, token: str | None = None) -> dict:
    headers = {"x-nf-sign": token if token is not None else sign(valid_payload())}
    if ip:
        headers["x-nf-client-connection-ip"] = ip
    return headers


class TestSignatureVerification:
    def test_valid_token(self):
        assert verify_netlify_signature(sign(valid_payload()), SECRET)

    @pytest.mark.parametrize(
        "token",
        [
            sign(valid_payload(), secret="another-secret"),
            sign(valid_payload(iss="someone-else")),
            sign(valid_payload(exp=int(time.time()) - 3600)),
            sign(valid_payload(), alg="none"),
            sign({"iss": "netlify"}),  # no expiry
            "not-a-token",
            "a.b.c",
            "",
        ],
    )
    def test_rejected_tokens(self, token):
        assert not verify_netlify_signature(token, SECRET)

    def test_non_object_header_is_rejected(self):
        head = _b64(b"123")
        body = _b64(json.dumps(valid_payload()).encode())
        signature = _b64(hmac.new(SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
        assert not verify_netlify_signature(f"{head}.{body}.{signature}", SECRET)


class TestNetlifyOnlyAccess:
    def test_direct_calls_are_refused(self):
        client = _signed_client()
        response = client.post(UPLOAD, files={"file": ("export.csv", NESTED_CSV, "text/csv")})
        assert response.status_code == 401
        assert client.get("/api/v1/reporting/datasets/00000000-0000-4000-8000-000000000000").status_code == 401

    def test_forged_signature_is_refused(self):
        client = _signed_client()
        forged = sign(valid_payload(), secret="guessed")
        response = client.post(UPLOAD, files={"file": ("export.csv", NESTED_CSV, "text/csv")}, headers=_headers(token=forged))
        assert response.status_code == 401

    def test_signed_calls_work(self):
        client = _signed_client()
        response = client.post(UPLOAD, files={"file": ("export.csv", NESTED_CSV, "text/csv")}, headers=_headers())
        assert response.status_code == 201

    def test_health_check_needs_no_signature(self):
        assert _signed_client().get("/api/health").status_code == 200

    def test_no_secret_means_no_check_for_local_development(self):
        client = TestClient(create_app(Settings()))
        assert client.post(UPLOAD, files={"file": ("export.csv", NESTED_CSV, "text/csv")}).status_code == 201


class TestPerClientLimits:
    def test_rate_limit_is_per_visitor_behind_netlify(self):
        client = _signed_client(upload_rate_limit_per_minute=1)
        upload = lambda ip: client.post(UPLOAD, files={"file": ("e.csv", NESTED_CSV, "text/csv")}, headers=_headers(ip))
        assert upload("203.0.113.1").status_code == 201
        assert upload("203.0.113.2").status_code == 201  # a different visitor, not blocked by the first
        assert upload("203.0.113.1").status_code == 429

    def test_client_ip_header_is_ignored_without_a_signature(self):
        client = TestClient(create_app(Settings(upload_rate_limit_per_minute=1)))
        upload = lambda ip: client.post(
            UPLOAD, files={"file": ("e.csv", NESTED_CSV, "text/csv")}, headers={"x-nf-client-connection-ip": ip}
        )
        assert upload("203.0.113.1").status_code == 201
        assert upload("203.0.113.2").status_code == 429  # a spoofed header cannot buy a fresh limit

    def test_a_client_replaces_only_its_own_reports(self):
        store = DatasetStore(ttl_seconds=900, max_entries=32, max_per_owner=3)
        other = uuid4()
        store.put(other, object(), owner="client-b")
        mine = [uuid4() for _ in range(4)]
        for dataset_id in mine:
            store.put(dataset_id, object(), owner="client-a")
        assert store.get(mine[0]) is None  # client A's oldest made room
        assert all(store.get(d) is not None for d in mine[1:])
        assert store.get(other) is not None  # client B untouched


class TestReportByBody:
    def test_post_matches_get(self):
        client = TestClient(create_app(Settings()))
        dataset_id = client.post(UPLOAD, files={"file": ("e.csv", NESTED_CSV, "text/csv")}).json()["dataset"]["dataset_id"]
        url = f"/api/v1/reporting/datasets/{dataset_id}/report"
        by_body = client.post(url, json={"campaign": ["Alpha"], "sort": "impressions"})
        by_url = client.get(url, params={"campaign": "Alpha", "sort": "impressions"})
        assert by_body.status_code == 200
        assert by_body.json() == by_url.json()

    def test_body_rejects_unknown_fields(self):
        client = TestClient(create_app(Settings()))
        dataset_id = client.post(UPLOAD, files={"file": ("e.csv", NESTED_CSV, "text/csv")}).json()["dataset"]["dataset_id"]
        response = client.post(f"/api/v1/reporting/datasets/{dataset_id}/report", json={"unexpected": 1})
        assert response.status_code == 422


class TestProductionSettings:
    def test_docs_are_hidden_in_production(self):
        client = TestClient(create_app(Settings(environment="production")))
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(path).status_code == 404
        assert TestClient(create_app(Settings())).get("/openapi.json").status_code == 200

    def test_custom_conversions_from_settings_override_the_file(self, tmp_path, monkeypatch):
        config = tmp_path / "result_types.json"
        config.write_text(json.dumps({"custom_conversions": {"QuoteSent": "lead", "OrderPlaced": "conversion"}}))
        monkeypatch.setattr(result_types, "get_settings", lambda: Settings(custom_conversions={"OrderPlaced": "purchase"}))
        mapping = real_custom_conversions.__wrapped__(config)
        assert mapping == {"quotesent": "lead", "orderplaced": "purchase"}

    def test_unknown_family_in_settings_is_rejected(self, tmp_path, monkeypatch):
        monkeypatch.setattr(result_types, "get_settings", lambda: Settings(custom_conversions={"OrderPlaced": "sales"}))
        with pytest.raises(ValueError, match="DASH_CUSTOM_CONVERSIONS"):
            real_custom_conversions.__wrapped__(tmp_path / "missing.json")


class TestBrowserIsolation:
    """Writes started by other websites are refused; responses are never cached."""

    @staticmethod
    def _post(client: TestClient, **headers):
        return client.post(UPLOAD, files={"file": ("export.csv", NESTED_CSV, "text/csv")}, headers=headers)

    @pytest.mark.parametrize("site", ["cross-site", "same-site"])
    def test_writes_from_other_sites_are_refused(self, site):
        client = TestClient(create_app(Settings(cors_origins=[])))
        response = self._post(client, **{"sec-fetch-site": site, "origin": "https://www.digimediagrow.com"})
        assert response.status_code == 403

    @pytest.mark.parametrize("site", ["same-origin", "none"])
    def test_the_dashboard_itself_may_write(self, site):
        client = TestClient(create_app(Settings(cors_origins=[])))
        assert self._post(client, **{"sec-fetch-site": site}).status_code == 201

    def test_callers_without_browser_labels_are_unaffected(self):
        assert self._post(TestClient(create_app(Settings(cors_origins=[])))).status_code == 201

    def test_an_allowed_cors_origin_may_write(self):
        origin = "https://report.example.com"
        client = TestClient(create_app(Settings(cors_origins=[origin])))
        assert self._post(client, **{"sec-fetch-site": "cross-site", "origin": origin}).status_code == 201

    def test_reads_from_other_sites_still_get_cors_protection_only(self):
        client = TestClient(create_app(Settings(cors_origins=[])))
        response = client.get("/api/health", headers={"sec-fetch-site": "cross-site"})
        assert response.status_code == 200
        assert "access-control-allow-origin" not in response.headers

    def test_responses_are_never_cached(self):
        client = TestClient(create_app(Settings()))
        assert client.get("/api/health").headers["cache-control"] == "no-store"
        assert self._post(client).headers["cache-control"] == "no-store"
        assert self._post(client, **{"sec-fetch-site": "cross-site"}).headers.get("cache-control") == "no-store"

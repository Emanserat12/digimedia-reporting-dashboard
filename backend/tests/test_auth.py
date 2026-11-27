"""Sign-in for hosts with no identity-aware proxy (MANIFESTO S15): password hashes, signed session
cookies, throttling, and the gate in front of the API."""

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.auth import (
    REFRESH_AFTER_SECONDS,
    SignInThrottle,
    hash_password,
    normalise_users,
    verify_password,
)
from app.core.config import Settings
from app.main import create_app
from tests.test_api import NESTED_CSV, UPLOAD

SECRET = "x" * 40
LOGIN = "/api/v1/auth/login"
SESSION = "/api/v1/auth/session"
LOGOUT = "/api/v1/auth/logout"
GATED = f"/api/v1/reporting/datasets/{uuid4()}"  # a gated route; 410 once through the gate

ANA_PASSWORD = "correct horse battery staple"
BEN_PASSWORD = "another long passphrase here"


@pytest.fixture(scope="module")
def hashes() -> dict[str, str]:
    # Real-strength hashes are slow on purpose, so each is made once for the whole module.
    return {"ana": hash_password(ANA_PASSWORD), "ben": hash_password(BEN_PASSWORD)}


class FakeClock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


def make_client(hashes, clock: FakeClock | None = None, **settings) -> TestClient:
    settings.setdefault("auth_users", dict(hashes))
    settings.setdefault("auth_secret", SECRET)
    client = TestClient(create_app(Settings(**settings)))
    if clock is not None:
        client.app.state.auth._clock = clock
    return client


def sign_in(client: TestClient, username="ana", password=ANA_PASSWORD):
    return client.post(LOGIN, json={"username": username, "password": password})


class TestPasswordHashes:
    def test_round_trip(self, hashes):
        assert verify_password(ANA_PASSWORD, hashes["ana"])
        assert not verify_password("not the password", hashes["ana"])
        assert not verify_password(ANA_PASSWORD, hashes["ben"])

    def test_every_hash_has_its_own_salt(self, hashes):
        assert hash_password(ANA_PASSWORD) != hashes["ana"]

    def test_the_stored_value_never_contains_the_password(self, hashes):
        assert ANA_PASSWORD not in hashes["ana"] and hashes["ana"].startswith("scrypt$")

    @pytest.mark.parametrize("stored", ["", "plain-password", "scrypt$1$2$3", "scrypt$16$8$1$AAAA$AAAA", "bcrypt$x$y$z$a$b"])
    def test_malformed_or_weak_hashes_fail_closed(self, stored):
        assert not verify_password("anything", stored)

    def test_a_weak_cost_is_refused_at_startup(self):
        weak = hash_password("x" * 20).replace("$32768$", "$1024$")
        with pytest.raises(ValueError, match="hash"):
            normalise_users({"ana": weak})


class TestConfiguration:
    def test_account_names_are_normalised(self, hashes):
        users = Settings(auth_users={"  ANA ": hashes["ana"]}, auth_secret=SECRET).auth_users
        assert list(users) == ["ana"]

    def test_a_plain_password_is_refused(self):
        with pytest.raises(ValueError, match="never a plain password"):
            Settings(auth_users={"ana": "hunter2"}, auth_secret=SECRET)

    def test_a_short_secret_is_refused(self, hashes):
        with pytest.raises(ValueError, match="at least 32"):
            Settings(auth_users=dict(hashes), auth_secret="short")

    def test_duplicate_names_that_differ_only_by_case_are_refused(self, hashes):
        with pytest.raises(ValueError, match="twice"):
            Settings(auth_users={"Ana": hashes["ana"], "ana": hashes["ben"]}, auth_secret=SECRET)

    def test_unsafe_account_names_are_refused(self, hashes):
        with pytest.raises(ValueError, match="account names"):
            Settings(auth_users={"a b;c": hashes["ana"]}, auth_secret=SECRET)

    def test_blank_values_mean_not_set(self, monkeypatch):
        monkeypatch.setenv("DASH_AUTH_USERS", "")
        monkeypatch.setenv("DASH_AUTH_SECRET", "")
        monkeypatch.setenv("DASH_CUSTOM_CONVERSIONS", "")
        settings = Settings()
        assert not settings.sign_in_enabled and settings.custom_conversions == {}

    def test_the_settings_are_read_from_the_environment(self, hashes, monkeypatch):
        monkeypatch.setenv("DASH_AUTH_USERS", json.dumps({"Ana": hashes["ana"]}))
        monkeypatch.setenv("DASH_AUTH_SECRET", SECRET)
        settings = Settings()
        assert settings.sign_in_enabled and list(settings.auth_users) == ["ana"]

    def test_cookies_are_secure_in_production_only_by_default(self, hashes):
        assert Settings(environment="production").secure_cookies
        assert not Settings(environment="development").secure_cookies
        assert not Settings(environment="production", auth_cookie_secure=False).secure_cookies


class TestTheGate:
    def test_the_api_is_closed_without_a_session(self, hashes):
        client = make_client(hashes)
        response = client.get(GATED)
        assert response.status_code == 401 and response.json() == {"detail": "Sign in to continue."}
        assert client.post(UPLOAD, files={"file": ("e.csv", NESTED_CSV, "text/csv")}).status_code == 401

    def test_only_the_health_probe_and_the_sign_in_calls_are_open(self, hashes):
        client = make_client(hashes)
        assert client.get("/api/health").status_code == 200
        assert client.get(SESSION).status_code == 200
        assert client.post(LOGOUT).status_code == 204

    def test_the_health_probe_answers_200_with_a_trailing_slash_too(self, hashes):
        # Render probes /api/health/; a 401 or a redirect there fails the deploy.
        response = make_client(hashes).get("/api/health/", follow_redirects=False)
        assert response.status_code == 200 and response.json()["status"] == "ok"

    def test_the_dashboard_files_stay_public_so_the_sign_in_screen_can_load(self, hashes, tmp_path):
        (tmp_path / "index.html").write_text("<!doctype html><title>Dashboard</title>", encoding="utf-8")
        client = make_client(hashes, static_dir=str(tmp_path))
        assert client.get("/").status_code == 200

    def test_a_signed_in_browser_reaches_the_api(self, hashes):
        client = make_client(hashes)
        assert sign_in(client).status_code == 200
        assert client.get(GATED).status_code == 410  # past the gate: the report simply does not exist
        assert client.post(UPLOAD, files={"file": ("e.csv", NESTED_CSV, "text/csv")}).status_code == 201

    def test_no_sign_in_means_no_gate(self):
        client = TestClient(create_app(Settings()))
        assert client.get(GATED).status_code == 410
        assert client.get(SESSION).json() == {"auth_required": False, "authenticated": True, "username": None}
        assert client.post(LOGIN, json={"username": "a", "password": "b"}).status_code == 404

    def test_a_cross_site_sign_in_is_refused(self, hashes):
        client = make_client(hashes, cors_origins=[])
        response = client.post(LOGIN, json={"username": "ana", "password": ANA_PASSWORD}, headers={"sec-fetch-site": "cross-site"})
        assert response.status_code == 403


class TestSigningIn:
    def test_a_right_password_opens_a_session(self, hashes):
        client = make_client(hashes)
        response = sign_in(client, "ana")
        assert response.status_code == 200
        assert response.json() == {"auth_required": True, "authenticated": True, "username": "ana"}
        assert client.get(SESSION).json()["username"] == "ana"

    def test_the_account_name_is_not_case_sensitive(self, hashes):
        assert sign_in(make_client(hashes), "  ANA ").json()["username"] == "ana"

    def test_session_info_before_signing_in(self, hashes):
        assert make_client(hashes).get(SESSION).json() == {"auth_required": True, "authenticated": False, "username": None}

    def test_a_wrong_password_and_an_unknown_account_look_the_same(self, hashes):
        client = make_client(hashes)
        wrong = sign_in(client, "ana", "wrong password entirely")
        unknown = sign_in(client, "nobody", ANA_PASSWORD)
        assert wrong.status_code == unknown.status_code == 401
        assert wrong.json() == unknown.json()
        assert "set-cookie" not in wrong.headers and "set-cookie" not in unknown.headers

    def test_sign_in_answers_are_never_cached(self, hashes):
        assert sign_in(make_client(hashes)).headers["cache-control"] == "no-store"

    def test_the_password_is_never_echoed_back(self, hashes):
        response = sign_in(make_client(hashes), "ana", "wrong password entirely")
        assert "wrong password entirely" not in response.text

    @pytest.mark.parametrize(
        "body",
        [{}, {"username": "ana"}, {"username": "", "password": "x"}, {"username": "ana", "password": "x", "admin": True}, {"username": 1, "password": 2}, ["a"]],
    )
    def test_malformed_bodies_are_rejected(self, hashes, body):
        assert make_client(hashes).post(LOGIN, json=body).status_code == 422

    def test_only_json_is_accepted(self, hashes):
        client = make_client(hashes)
        assert client.post(LOGIN, data={"username": "ana", "password": ANA_PASSWORD}).status_code == 415

    def test_an_oversized_body_is_refused_before_it_is_read_into_memory(self, hashes):
        client = make_client(hashes)
        body = json.dumps({"username": "ana", "password": "p" * 10_000})
        assert client.post(LOGIN, content=body, headers={"content-type": "application/json"}).status_code == 413


class TestTheCookie:
    def test_in_production_it_is_host_prefixed_secure_httponly_and_strict(self, hashes):
        client = make_client(hashes, environment="production")
        cookie = sign_in(client).headers["set-cookie"]
        assert cookie.startswith("__Host-dash_session=")
        for attribute in ("Path=/", "HttpOnly", "SameSite=Strict", "Secure"):
            assert attribute in cookie
        assert "Domain" not in cookie

    def test_in_development_it_works_over_plain_http(self, hashes):
        cookie = sign_in(make_client(hashes)).headers["set-cookie"]
        assert cookie.startswith("dash_session=") and "Secure" not in cookie and "HttpOnly" in cookie

    def test_the_cookie_value_holds_no_password_or_hash(self, hashes):
        value = sign_in(make_client(hashes)).headers["set-cookie"].split(";")[0].split("=", 1)[1]
        assert ANA_PASSWORD not in value and "scrypt" not in value

    def test_logging_out_clears_it(self, hashes):
        client = make_client(hashes)
        sign_in(client)
        response = client.post(LOGOUT)
        assert response.status_code == 204 and "Max-Age=0" in response.headers["set-cookie"]
        assert client.get(GATED).status_code == 401


class TestSessionLifetime:
    def _client_with_clock(self, hashes, **settings):
        clock = FakeClock()
        return make_client(hashes, clock, **settings), clock

    def test_a_tampered_cookie_is_refused(self, hashes):
        client, _ = self._client_with_clock(hashes)
        sign_in(client)
        value = client.cookies.get("dash_session")
        body, signature = value.split(".")
        for forged in (f"{body}.{signature[:-2]}AA", f"{body[:-2]}AA.{signature}", "garbage", ".", ""):
            client.cookies.set("dash_session", forged)
            assert client.get(GATED).status_code == 401

    def test_a_cookie_signed_with_another_secret_is_refused(self, hashes):
        other = make_client(hashes, auth_secret="y" * 40)
        sign_in(other)
        client = make_client(hashes)
        client.cookies.set("dash_session", other.cookies.get("dash_session"))
        assert client.get(GATED).status_code == 401

    def test_an_unused_session_ends_after_the_idle_period(self, hashes):
        client, clock = self._client_with_clock(hashes, auth_idle_minutes=30)
        sign_in(client)
        clock.now += 29 * 60
        assert client.get(GATED).status_code == 410  # still in; this request refreshes it
        clock.now += 31 * 60
        assert client.get(GATED).status_code == 401

    def test_use_keeps_a_session_alive_until_its_absolute_limit(self, hashes):
        client, clock = self._client_with_clock(hashes, auth_idle_minutes=30, auth_session_max_hours=2)
        sign_in(client)
        for _ in range(3):  # 3 x 25 minutes of steady use
            clock.now += 25 * 60
            assert client.get(GATED).status_code == 410
        clock.now += 50 * 60  # past two hours since sign-in, though used moments ago
        assert client.get(GATED).status_code == 401

    def test_the_cookie_is_reissued_while_in_use_but_not_on_every_request(self, hashes):
        client, clock = self._client_with_clock(hashes)
        sign_in(client)
        assert "set-cookie" not in client.get(GATED).headers
        clock.now += REFRESH_AFTER_SECONDS + 1
        assert "set-cookie" in client.get(GATED).headers

    def test_a_removed_account_loses_its_session(self, hashes):
        client, _ = self._client_with_clock(hashes)
        sign_in(client)
        cookie = client.cookies.get("dash_session")
        fewer = make_client({"ben": hashes["ben"]})
        fewer.cookies.set("dash_session", cookie)
        assert fewer.get(GATED).status_code == 401

    def test_a_changed_password_ends_old_sessions(self, hashes):
        client, _ = self._client_with_clock(hashes)
        sign_in(client)
        cookie = client.cookies.get("dash_session")
        changed = make_client({"ana": hash_password("a completely new passphrase")})
        changed.cookies.set("dash_session", cookie)
        assert changed.get(GATED).status_code == 401


class TestThrottling:
    def test_repeated_wrong_passwords_lock_the_account_for_a_while(self, hashes):
        client = make_client(hashes)
        for _ in range(8):
            assert sign_in(client, "ana", "wrong password entirely").status_code == 401
        locked = sign_in(client, "ana", "wrong password entirely")
        assert locked.status_code == 429
        assert int(locked.headers["retry-after"]) > 0 and "minute" in locked.json()["detail"]

    def test_the_right_password_does_not_get_past_a_lock(self, hashes):
        client = make_client(hashes)
        for _ in range(8):
            sign_in(client, "ana", "wrong password entirely")
        assert sign_in(client, "ana", ANA_PASSWORD).status_code == 429

    def test_locking_one_account_leaves_the_others_alone(self, hashes):
        client = make_client(hashes)
        for _ in range(8):
            sign_in(client, "ana", "wrong password entirely")
        assert sign_in(client, "ben", BEN_PASSWORD).status_code == 200

    def test_a_correct_sign_in_does_not_use_up_the_allowance(self, hashes):
        client = make_client(hashes)
        for _ in range(20):
            assert sign_in(client, "ana", ANA_PASSWORD).status_code == 200

    def test_failures_beyond_the_window_are_forgotten(self):
        clock = FakeClock()
        throttle = SignInThrottle(account_limit=3, address_limit=10, window_seconds=60, clock=clock)
        assert all(throttle.attempt("ana", "1.1.1.1") is None for _ in range(3))
        wait = throttle.attempt("ana", "1.1.1.1")
        assert wait is not None and 0 < wait <= 60
        clock.now += 61
        assert throttle.attempt("ana", "1.1.1.1") is None

    def test_one_address_cannot_try_many_accounts_forever(self):
        throttle = SignInThrottle(account_limit=3, address_limit=5, window_seconds=60, clock=FakeClock())
        assert all(throttle.attempt(f"user{i}", "9.9.9.9") is None for i in range(5))
        assert throttle.attempt("user99", "9.9.9.9") is not None
        assert throttle.attempt("user99", "8.8.8.8") is None

    def test_a_blocked_attempt_is_not_counted_twice(self):
        throttle = SignInThrottle(account_limit=1, address_limit=10, window_seconds=60, clock=FakeClock())
        throttle.attempt("ana", "1.1.1.1")
        for _ in range(5):
            assert throttle.attempt("ana", "1.1.1.1") is not None
        assert len(throttle._attempts[("address", "1.1.1.1")]) == 1


class TestPerPersonSlots:
    def test_each_account_has_its_own_report_slots(self, hashes):
        ana, ben = make_client(hashes), None
        ben = TestClient(ana.app)
        sign_in(ana, "ana", ANA_PASSWORD)
        sign_in(ben, "ben", BEN_PASSWORD)

        def upload(client):
            response = client.post(UPLOAD, files={"file": ("e.csv", NESTED_CSV, "text/csv")})
            assert response.status_code == 201
            return response.json()["dataset"]["dataset_id"]

        first, *_ = [upload(ana) for _ in range(4)]  # the cap is 3 per person
        other = upload(ben)
        assert ana.post(f"/api/v1/reporting/datasets/{first}/report", json={}).status_code == 410
        assert ben.post(f"/api/v1/reporting/datasets/{other}/report", json={}).status_code == 200

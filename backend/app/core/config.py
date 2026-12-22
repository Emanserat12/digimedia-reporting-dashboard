"""Pydantic settings registry. All guardrail limits live here; see .spec_vault/MANIFESTO.md §5."""

from functools import lru_cache

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # env_ignore_empty: a blank `DASH_AUTH_USERS=` (from .env.example, or an unfilled dashboard
    # field) means "not set", instead of failing to parse as JSON.
    model_config = SettingsConfigDict(env_prefix="DASH_", env_file=".env", extra="ignore", env_ignore_empty=True)

    # "production" hides the interactive API docs (/docs, /redoc, /openapi.json).
    environment: str = "development"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # Shared secret of Netlify's signed proxy (x-nf-sign). When set, every /api request except
    # /api/health must carry a valid signature, so the backend answers only through the site.
    # Empty = no check (local development).
    netlify_signing_secret: SecretStr = SecretStr("")

    # Custom conversion name -> result family, merged over config/result_types.json, so a
    # client's conversion names can live in the deployment's settings instead of the repository.
    # Example: DASH_CUSTOM_CONVERSIONS='{"OrderConfirmed": "purchase"}'
    custom_conversions: dict[str, str] = {}

    # Folder holding the built dashboard (frontend/dist). When set, the API serves the dashboard
    # too, so page and API share one address (the Cloud Run image sets /app/static).
    static_dir: str = ""
    # Behind Google's Identity-Aware Proxy every request comes from Google's proxy, so per-visitor
    # limits key on the signed-in user IAP names instead. Only enable where IAP guards every request.
    trust_iap_headers: bool = False

    # Sign-in for hosts with no identity-aware proxy in front (Render). Empty = no sign-in here:
    # the host (Cloud Run IAP, the own-server web server) is the gate instead. Usernames map to
    # scrypt hashes made by ``python -m app.core.auth``; plain passwords are never accepted.
    # Example: DASH_AUTH_USERS='{"ana": "scrypt$32768$8$3$<salt>$<hash>"}'
    auth_users: dict[str, str] = {}
    # Signs the session cookie. At least 32 random characters; changing it signs everyone out.
    auth_secret: SecretStr = SecretStr("")
    auth_session_max_hours: int = Field(default=12, gt=0)  # absolute: sign in again after this
    auth_idle_minutes: int = Field(default=60, gt=0)  # sliding: sign in again after this long unused
    # None = secure cookies in production, plain cookies in development (http://localhost).
    auth_cookie_secure: bool | None = None

    max_upload_bytes: int = Field(default=7 * 1024 * 1024, gt=0)  # Netlify proxy refuses bodies over ~8 MB
    max_xlsx_uncompressed_bytes: int = Field(default=50 * 1024 * 1024, gt=0)
    max_xlsx_entries: int = Field(default=256, gt=0)
    max_xlsx_compression_ratio: int = Field(default=100, gt=0)
    max_data_rows: int = Field(default=100_000, gt=0)
    max_columns: int = Field(default=64, gt=0)

    cache_ttl_seconds: int = Field(default=900, gt=0)
    max_datasets: int = Field(default=32, gt=0)
    # A client's newest uploads replace its own oldest ones, so one client cannot evict others.
    max_datasets_per_client: int = Field(default=3, gt=0)

    upload_rate_limit_per_minute: int = Field(default=10, gt=0)
    query_rate_limit_per_minute: int = Field(default=180, gt=0)

    # PDF export (app/export). The report is printed by a locked-down headless Chromium.
    # Empty chromium_path = the browser Playwright installed (the Docker image sets its own).
    chromium_path: str = ""
    # False hides the Download PDF button and refuses the endpoint: for hosts too small to run a
    # headless browser beside the in-memory reports (Render's free 512 MB plan).
    export_enabled: bool = True
    # Chromium's own sandbox needs kernel features some hosts lack (Cloud Run). Turn it off only
    # there; the page is our own escaped markup with scripting and network disabled (SECURITY.md).
    chromium_sandbox: bool = True
    export_timeout_seconds: float = Field(default=45.0, gt=0)
    export_max_concurrent: int = Field(default=1, gt=0)  # a Chromium is hundreds of MB
    export_rate_limit_per_minute: int = Field(default=6, gt=0)
    export_max_page_px: int = Field(default=19_000, gt=1000, le=19_200)  # PDF page-size ceiling
    export_max_pages: int = Field(default=12, gt=0)
    # Rows listed per table in the PDF; the total line always covers every row. Retried lower when
    # the report would still be too long.
    export_max_rows: int = Field(default=150, gt=0)

    meta_app_id: str = ""
    meta_app_secret: SecretStr = SecretStr("")
    meta_ad_account_id: str = ""


    @model_validator(mode="after")
    def _check_sign_in(self) -> "Settings":
        # Imported here: auth.py imports Settings from this module.
        from app.core.auth import normalise_users

        self.auth_users = normalise_users(self.auth_users)
        if self.auth_users and len(self.auth_secret.get_secret_value()) < 32:
            raise ValueError("DASH_AUTH_SECRET must be at least 32 characters when DASH_AUTH_USERS is set.")
        return self

    @property
    def sign_in_enabled(self) -> bool:
        return bool(self.auth_users)

    @property
    def secure_cookies(self) -> bool:
        if self.auth_cookie_secure is not None:
            return self.auth_cookie_secure
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()

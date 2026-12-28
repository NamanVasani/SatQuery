import os
from functools import lru_cache
from typing import Literal, Optional
from urllib.parse import urlparse
from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App settings read from environment variables and .env."""

    cdse_client_id: str = ""
    cdse_client_secret: Optional[SecretStr] = None
    stac_url: str = "https://stac.dataspace.copernicus.eu/v1"
    process_url: str = "https://sh.dataspace.copernicus.eu/process/v1"
    token_url: str = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    local_only: bool = True
    llm_model: str = "llama3.2:3b"
    # Docker reaches the host's Ollama via host.docker.internal.
    ollama_url: str = "http://127.0.0.1:11434"
    ohsome_api_key: Optional[SecretStr] = None
    overpass_api_key: Optional[SecretStr] = None
    # SATQUERY_DEMO=1 replays a recorded real run (no keys needed); see app/demo.py.
    satquery_demo: bool = False
    # SATQUERY_LIGHT_SERVER=1: saved real results for ready places only, never a heavy run (small free
    # hosts); accounts and reports work as always. See app/light_server.py.
    satquery_light_server: bool = False
    # Accounts: every page and API call needs a signed-in user (except in demo mode).
    auth_required: bool = True
    # SQLite file for users, sessions and saved reports; empty = backend/data/satquery.sqlite3.
    satquery_db_path: str = ""
    # Hosted database: a PostgreSQL URL (e.g. the Supabase pooler URL). When set,
    # users, sessions and reports live there instead of the SQLite file.
    database_url: Optional[SecretStr] = None
    # Session cookie flags. Use secure=1 behind HTTPS; samesite "none" also needs secure.
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    # Optional first-run admin seed (local development only; never commit these values).
    satquery_admin_email: str = ""
    satquery_admin_password: Optional[SecretStr] = None
    # Optional CAPTCHA on sign-in/sign-up (Cloudflare Turnstile, free). Off unless BOTH keys are set.
    turnstile_site_key: str = ""
    turnstile_secret_key: Optional[SecretStr] = None
    # Copernicus processing is known to be refused until this date (YYYY-MM-DD, empty = unknown).
    # Planet chat and the monsoon tracker do not start processing before it.
    satellite_quota_blocked_until: str = ""
    # Test/demo switch: planet chat and the monsoon tracker use clearly labelled sample values
    # instead of Copernicus (no quota is spent). Never on in production.
    satquery_sample_checks: bool = False
    # Planet chat ("Ask the Earth") budget: places per question, per person per day, whole app per day.
    planet_max_places: int = 10
    planet_user_daily_places: int = 20
    planet_global_daily_places: int = 100
    # Monsoon tracker: months it runs in (1-12, comma separated), whether the weekly job is on,
    # and the most flood checks the whole app may spend per ISO week.
    monsoon_months: str = "6,7,8,9"
    # Off since 15 Dec 2026: the old India-only weekly district tracker is no longer shown (the Floods
    # "Rainy season" tab now works for any country on demand). Set MONSOON_SCHEDULER=true to bring it back.
    monsoon_scheduler: bool = False
    monsoon_max_checks_per_week: int = 16
    # Night lights (NASA Black Marble). A free NASA Earthdata download token; see docs/NIGHT_LIGHTS.md.
    nasa_earthdata_token: Optional[SecretStr] = None
    # NIGHTLIGHTS_SAMPLE=1 shows clearly labelled sample data instead of downloading from NASA.
    nightlights_sample: bool = False
    # Disk space for cached NASA tiles (gigabytes); oldest tiles are removed first.
    nightlights_cache_gb: float = 4.0
    # Online deploys: most satellite analyses one person may start per day (0 = no daily limit).
    # Admins are not limited. Counted in memory, so a restart starts a fresh day count.
    user_daily_analyses: int = 0
    # Online deploys: total disk (gigabytes) for all download caches under backend/data
    # (0 = keep each cache's own local limit). The oldest cached files are removed first.
    satquery_cache_gb: float = 0.0
    # "My places" alert e-mails (off unless all of SMTP_HOST, SMTP_USERNAME, SMTP_PASSWORD are set).
    # Free options: a Gmail app password (smtp.gmail.com:587) or Brevo's free plan (smtp-relay.brevo.com:587).
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: Optional[SecretStr] = None
    # The "From" address; defaults to SMTP_USERNAME. Brevo needs a sender verified in its dashboard.
    alert_email_from: str = ""
    # Optional: a long random secret. When set, POST /api/watch/run-due with header
    # X-Watch-Secret runs the due place checks (for a free Cloud Scheduler job on Cloud Run).
    watch_cron_secret: Optional[SecretStr] = None
    model_config = SettingsConfigDict(env_file=(".env", "API_KEY.env"), extra="ignore")

    @field_validator("ollama_url")
    @classmethod
    def ollama_stays_local(cls, value: str) -> str:
        # Prompts must never leave this computer: loopback, or Docker's host alias.
        """Only allow an Ollama URL on this machine."""
        host = urlparse(value).hostname
        if host not in {"127.0.0.1", "localhost", "::1", "host.docker.internal"}:
            raise ValueError("OLLAMA_URL must point to this computer")
        return value

    @property
    def hosted(self) -> bool:
        """True when running online (a Postgres DATABASE_URL, or inside a Hugging Face Space)."""
        return bool(self.database_url and self.database_url.get_secret_value()) or bool(
            os.environ.get("SPACE_ID")
        )

    @property
    def origins(self) -> list[str]:
        """Allowed CORS origins as a list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return the cached app settings."""
    return Settings()

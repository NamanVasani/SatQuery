from functools import lru_cache
from typing import Literal, Optional
from urllib.parse import urlparse
from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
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
    # ollama: local LLM required (default). rules: deterministic planner only,
    # no LLM (used for public demos). auto: try Ollama, fall back to rules.
    planner: Literal["ollama", "rules", "auto"] = "ollama"
    # Extra Host headers accepted when deployed behind a public hostname.
    allowed_hosts: str = "localhost,127.0.0.1,testserver"
    ohsome_api_key: Optional[SecretStr] = None
    overpass_api_key: Optional[SecretStr] = None
    model_config = SettingsConfigDict(env_file=(".env", "API_KEY.env"), extra="ignore")

    @field_validator("ollama_url")
    @classmethod
    def ollama_stays_local(cls, value: str) -> str:
        # Prompts must never leave this computer: loopback, or Docker's host alias.
        host = urlparse(value).hostname
        if host not in {"127.0.0.1", "localhost", "::1", "host.docker.internal"}:
            raise ValueError("OLLAMA_URL must point to this computer")
        return value

    @property
    def hosts(self) -> list[str]:
        return [host.strip() for host in self.allowed_hosts.split(",") if host.strip()]

    @property
    def origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

@lru_cache
def get_settings() -> Settings:
    return Settings()

from functools import lru_cache
from typing import Optional
from pydantic import SecretStr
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
    ohsome_api_key: Optional[SecretStr] = None
    overpass_api_key: Optional[SecretStr] = None
    model_config = SettingsConfigDict(env_file=(".env", "API_KEY.env"), extra="ignore")

    @property
    def origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

@lru_cache
def get_settings() -> Settings:
    return Settings()

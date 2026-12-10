"""Runtime settings for the Flagvane API, read from the environment."""

from functools import lru_cache

from pydantic import Field
from webbpulse.config import BaseServiceSettings


class Settings(BaseServiceSettings):
    """Settings for the Flagvane API.

    Attributes:
        service_name: Logical service name, which becomes the OpenTelemetry service.name.
        flags_table: Name of the DynamoDB single table holding every tenant's flags.
        directory_table: Name of the DynamoDB org directory table: orgs, slugs and the
            user-to-org mirror, read by the service role only.
        sdk_keys_table: Name of the DynamoDB table holding SDK key hashes.
    """

    service_name: str = Field(default="flagvane-api")
    flags_table: str = Field(default="flagvane-local-flags")
    directory_table: str = Field(default="flagvane-local-directory")
    sdk_keys_table: str = Field(default="flagvane-local-sdk-keys")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Build the settings once, on first use rather than at import.

    Returns:
        The process-wide settings.
    """
    return Settings()

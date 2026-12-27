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
        rate_limits_table: Name of the DynamoDB table the SDK routes' per-key and
            failed-authentication counters live in.
        identity_enabled: Whether the API serves the console's sign-in under ``/api/auth``.
            Off until the identity tables, signing keys and ``IDENTITY_*`` variables exist.
        identity_device_grant_enabled: Whether ``flagvane login`` can sign a person in through the
            OAuth device grant, and the management API accepts the device tokens it issues. Read from
            ``IDENTITY_DEVICE_GRANT_ENABLED``, the same switch that mounts the issuer's device routes.
        identity_table_prefix: Prefix of the identity tables, which are named
            ``<prefix>-<logical name>``.
        snapshot_bucket: Name of the S3 bucket config snapshots are published to, or ``None``
            to skip publishing until the bucket exists.
        identity_frontend_base_url: The console's https URL, which the identity routes build
            email links from and Stripe sends customers back to. ``None`` leaves Checkout and
            the billing portal unavailable.
        snapshot_cdn_url: Base URL of the CloudFront distribution serving the snapshot bucket,
            such as ``https://d111111abcdef8.cloudfront.net``, or ``None`` to keep SDKs on
            ``GET /v1/config`` alone.
        snapshot_distribution_id: ID of the CloudFront distribution serving the snapshot bucket,
            which an org's erasure invalidates, or ``None`` to skip the invalidation.
        kek_store_table: Name of the DynamoDB key-store table holding each org's KEK, or ``None``
            while there is none, which leaves ``DELETE /v1/orgs/{org_id}`` unregistered.
        tenant_cmk_arn: ARN of the shared KMS key that wraps each org's KEK, or ``None`` while
            there is none, which leaves ``DELETE /v1/orgs/{org_id}`` unregistered.
    """

    service_name: str = Field(default="flagvane-api")
    flags_table: str = Field(default="flagvane-local-flags")
    directory_table: str = Field(default="flagvane-local-directory")
    sdk_keys_table: str = Field(default="flagvane-local-sdk-keys")
    rate_limits_table: str = Field(default="flagvane-local-rate-limits")
    identity_enabled: bool = Field(default=False)
    identity_device_grant_enabled: bool = Field(default=False)
    identity_table_prefix: str = Field(default="flagvane-local")
    snapshot_bucket: str | None = Field(default=None)
    identity_frontend_base_url: str | None = Field(default=None)
    snapshot_cdn_url: str | None = Field(default=None, pattern=r"^https://[^/\s]+/?$")
    snapshot_distribution_id: str | None = Field(default=None)
    kek_store_table: str | None = Field(default=None)
    tenant_cmk_arn: str | None = Field(default=None)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Build the settings once, on first use rather than at import.

    Returns:
        The process-wide settings.
    """
    return Settings()

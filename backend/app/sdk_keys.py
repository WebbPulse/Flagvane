"""Per-environment SDK keys: minted, listed, revoked and resolved.

Server and client keys are `webbpulse.identity.api_keys` records in their own table, so only a
key's SHA-256 is stored and the plaintext exists once, in the mint response. A key belongs to
one org, project and environment and carries no management authority: it only reads that
environment's config, and a client key reads only the flags marked client-side.
"""

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from webbpulse.identity.api_keys import ApiKeyRecord, ApiKeyStore, mint, verify
from webbpulse.tenancy.core import OrgContext, OrgId

from app.models import Flag, MintedSdkKey, SdkKey, SdkKeyCreate, SdkKeyKind
from app.store import FlagStore, NotFoundError

CONFIG_READ_SCOPE: Final = "config:read"
"""The one scope every SDK key carries."""

PROJECT_FIELD: Final = "project"
"""The key metadata field naming the project the key reads."""

ENVIRONMENT_FIELD: Final = "environment"
"""The key metadata field naming the environment the key reads."""

SERVER_KIND: Final[SdkKeyKind] = "server"
"""The kind of key that reads every flag."""

CLIENT_KIND: Final[SdkKeyKind] = "client"
"""The kind of key that reads only client-side flags."""


@dataclass(frozen=True, slots=True)
class SdkPrincipal:
    """The environment a verified SDK key reads, and how much of it.

    Attributes:
        org_id: The org the key belongs to.
        project_key: The project it reads.
        environment_key: The environment it reads.
        kind: Whether it is a server or a client key.
    """

    org_id: OrgId
    project_key: str
    environment_key: str
    kind: SdkKeyKind

    @property
    def subject(self) -> str:
        """The subject the key acts as: its environment, never the person who minted it."""
        return _subject(self.project_key, self.environment_key)

    def can_read(self, flag: Flag) -> bool:
        """Whether this key may read a flag.

        Args:
            flag: The flag.

        Returns:
            True for a server key, and for a client key only when the flag is client-side.
        """
        return self.kind == SERVER_KIND or flag.client_side

    def readable(self, flags: Iterable[Flag]) -> list[Flag]:
        """Keep only the flags this key may read.

        Args:
            flags: The environment's flags.

        Returns:
            Those this key may read, in their original order.
        """
        return [flag for flag in flags if self.can_read(flag)]


@dataclass(frozen=True, slots=True)
class _Binding:
    """What an SDK key record is bound to.

    Attributes:
        kind: Whether it is a server or a client key.
        project_key: The project it reads.
        environment_key: The environment it reads.
    """

    kind: SdkKeyKind
    project_key: str
    environment_key: str


def _binding(record: ApiKeyRecord) -> _Binding | None:
    """Read what an API key record is bound to, when it is an SDK key at all.

    Args:
        record: The stored record.

    Returns:
        Its binding, or ``None`` for a record that is not a well-formed SDK key.
    """
    project_key = record.metadata.get(PROJECT_FIELD)
    environment_key = record.metadata.get(ENVIRONMENT_FIELD)
    if not isinstance(project_key, str) or not isinstance(environment_key, str):
        return None
    if record.kind == SERVER_KIND:
        return _Binding(SERVER_KIND, project_key, environment_key)
    if record.kind == CLIENT_KIND:
        return _Binding(CLIENT_KIND, project_key, environment_key)
    return None


def _subject(project_key: str, environment_key: str) -> str:
    """The subject an SDK key acts as: its environment, never the person who minted it.

    Args:
        project_key: The project.
        environment_key: The environment.

    Returns:
        The subject.
    """
    return f"sdk:{project_key}:{environment_key}"


def _view(record: ApiKeyRecord, binding: _Binding) -> SdkKey:
    """Render a stored SDK key without its hash.

    Args:
        record: The stored record.
        binding: What it is bound to.

    Returns:
        The key as listed.
    """
    return SdkKey(
        id=record.revoke_handle,
        kind=binding.kind,
        name=record.name,
        prefix=record.prefix,
        project_key=binding.project_key,
        environment_key=binding.environment_key,
        created_at=datetime.fromisoformat(record.created_at),
        created_by=record.created_by,
        revoked_at=datetime.fromisoformat(record.revoked_at) if record.revoked_at else None,
    )


class SdkKeyService:
    """Mints, lists, revokes and resolves SDK keys over an `ApiKeyStore`."""

    def __init__(self, keys: ApiKeyStore, store: FlagStore) -> None:
        """Bind the service to its key store and the flag store holding environments.

        Args:
            keys: The SDK key store.
            store: The flag store, to check an environment exists and is live.
        """
        self._keys = keys
        self._store = store

    async def mint_key(
        self, ctx: OrgContext, project_key: str, environment_key: str, body: SdkKeyCreate
    ) -> MintedSdkKey:
        """Mint a key for a live environment, returning its secret this once.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.
            body: The key's kind and name.

        Returns:
            The minted key with its secret.
        """
        await self._store.require_live_environment(ctx, project_key, environment_key)
        minted = await asyncio.to_thread(
            mint,
            user_id=_subject(project_key, environment_key),
            tenant_id=ctx.org_id,
            scopes=(CONFIG_READ_SCOPE,),
            name=body.name,
            store=self._keys,
            kind=body.kind,
            created_by=ctx.user_id,
            metadata={PROJECT_FIELD: project_key, ENVIRONMENT_FIELD: environment_key},
        )
        listed = _view(minted.record, _Binding(body.kind, project_key, environment_key))
        return MintedSdkKey(**listed.model_dump(), secret=minted.plaintext)

    async def list_keys(self, ctx: OrgContext, project_key: str, environment_key: str) -> list[SdkKey]:
        """List an environment's keys, revoked ones included, oldest first.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.

        Returns:
            The keys.
        """
        await self._store.get_environment(ctx, project_key, environment_key)
        records = await asyncio.to_thread(self._keys.list_for_tenant, ctx.org_id)
        listed: list[SdkKey] = []
        for record in records:
            binding = _binding(record)
            if binding is not None and (binding.project_key, binding.environment_key) == (project_key, environment_key):
                listed.append(_view(record, binding))
        return sorted(listed, key=lambda key: (key.created_at, key.id))

    async def revoke_key(self, ctx: OrgContext, project_key: str, environment_key: str, key_id: str) -> SdkKey:
        """Revoke one of an environment's keys. Revoking a revoked key changes nothing.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.
            key_id: The key's id.

        Returns:
            The key as it now stands.

        Raises:
            NotFoundError: When the environment has no key with that id in the caller's org.
        """
        await self._store.get_environment(ctx, project_key, environment_key)
        record = await asyncio.to_thread(self._keys.get_by_id, ctx.org_id, key_id)
        binding = _binding(record) if record is not None else None
        if (
            record is None
            or binding is None
            or (binding.project_key, binding.environment_key) != (project_key, environment_key)
        ):
            msg = f"The SDK key {key_id!r} does not exist."
            raise NotFoundError(msg)
        if not record.is_revoked:
            await asyncio.to_thread(self._keys.revoke, record.key_hash)
            record = await asyncio.to_thread(self._keys.get, record.key_hash) or record
        return _view(record, binding)

    async def resolve(self, secret: str) -> SdkPrincipal | None:
        """Resolve a presented key to the environment it reads.

        Args:
            secret: The presented key.

        Returns:
            The principal, or ``None`` for a malformed, unknown, revoked or non-SDK key alike.
        """
        record = await asyncio.to_thread(verify, secret, self._keys, touch=False)
        if record is None:
            return None
        binding = _binding(record)
        if binding is None:
            return None
        return SdkPrincipal(OrgId(record.tenant_id), binding.project_key, binding.environment_key, binding.kind)

"""Pending invites in DynamoDB, beside the memberships of the org they are to.

Each invite is one item of the org-scoped table, ``<org_id>#INVITE`` / ``<invite_id>``, so an
org's invites are erased with the rest of its partition and no key can name another org's.
"""

import asyncio
from collections.abc import Sequence
from typing import Final

from boto3.dynamodb.conditions import Attr, ConditionBase, Key
from webbpulse.dynamodb import ConditionFailed, Repository
from webbpulse.pagination import iter_all
from webbpulse.tenancy.core import OrgId, partition_key

from app.invites import Invite, InviteRemoval

INVITE_ENTITY: Final = "INVITE"
"""The entity name leading an invite's partition after the org id."""


def _key(org_id: OrgId, invite_id: str) -> dict[str, str]:
    """Build an invite's primary key.

    Args:
        org_id: The org.
        invite_id: The invite's id.

    Returns:
        The key.
    """
    return {"pk": partition_key(org_id, INVITE_ENTITY), "sk": invite_id}


class DynamoInviteStore:
    """The ``InviteStore`` over the org-scoped table."""

    def __init__(self, repository: Repository) -> None:
        """Wrap the table.

        Args:
            repository: The repository over the org-scoped table.
        """
        self._repository = repository

    async def add(self, invite: Invite) -> None:
        """Store an invite whose id is not in use.

        Args:
            invite: The invite.

        Raises:
            webbpulse.dynamodb.ConditionFailed: When the org already has an invite with this id.
        """
        await self._put(invite, Attr("pk").not_exists())

    async def get(self, org_id: OrgId, invite_id: str) -> Invite | None:
        """Read one invite of an org.

        Args:
            org_id: The org.
            invite_id: The invite's id.

        Returns:
            The invite, or ``None`` when the org has no such pending invite.
        """
        item = await asyncio.to_thread(self._repository.get, _key(org_id, invite_id), consistent=True)
        return None if item is None else Invite.model_validate(item)

    async def list(self, org_id: OrgId) -> Sequence[Invite]:
        """Read every pending invite of an org, expired ones included.

        Args:
            org_id: The org.

        Returns:
            The invites, ordered by id.
        """
        condition = Key("pk").eq(partition_key(org_id, INVITE_ENTITY))
        items = await asyncio.to_thread(
            lambda: list(
                iter_all(self._repository.query_pages(condition, consistent=True), reason="completeness-check")
            )
        )
        return tuple(Invite.model_validate(item) for item in items)

    async def replace(self, invite: Invite, *, token_hash: str) -> bool:
        """Overwrite an invite only while it still carries a given token hash.

        Args:
            invite: The invite's new state.
            token_hash: The hash the stored invite must still carry.

        Returns:
            False when the invite was used, revoked or replaced first.
        """
        return await self._overwrite(invite.model_copy(update={"accept_id": None}), Attr("token_hash").eq(token_hash))

    async def claim(self, invite: Invite, accept_id: str) -> bool:
        """Mark an invite as being accepted, only while it carries this token hash and no other mark.

        Args:
            invite: The invite as read.
            accept_id: The accept's random id.

        Returns:
            False when the invite was used, revoked, replaced or claimed first.
        """
        claimed = invite.model_copy(update={"accept_id": accept_id})
        unclaimed = Attr("token_hash").eq(invite.token_hash) & Attr("accept_id").not_exists()
        return await self._overwrite(claimed, unclaimed)

    async def release(self, invite: Invite, accept_id: str) -> bool:
        """Make a claimed invite usable again, only while it still carries this accept's mark.

        Args:
            invite: The invite as read before it was claimed.
            accept_id: The accept's random id.

        Returns:
            False when the invite was revoked or replaced since, which is left as it is.
        """
        return await self._overwrite(invite.model_copy(update={"accept_id": None}), Attr("accept_id").eq(accept_id))

    async def remove(self, org_id: OrgId, invite_id: str) -> InviteRemoval:
        """Delete an invite whatever token or mark it carries.

        Args:
            org_id: The org.
            invite_id: The invite's id.

        Returns:
            ``removed`` when a usable invite was deleted, ``claimed`` when the one deleted was being
            accepted, and ``absent`` when there was none.
        """
        if await self._delete(org_id, invite_id, Attr("pk").exists() & Attr("accept_id").not_exists()):
            return "removed"
        return "claimed" if await self._delete(org_id, invite_id, Attr("pk").exists()) else "absent"

    async def _overwrite(self, invite: Invite, condition: ConditionBase) -> bool:
        """Write an invite over the stored one under a condition.

        Args:
            invite: The invite's new state.
            condition: What the stored item must satisfy.

        Returns:
            False when it did not.
        """
        try:
            await self._put(invite, condition)
        except ConditionFailed:
            return False
        return True

    async def _put(self, invite: Invite, condition: ConditionBase) -> None:
        """Write an invite under a condition.

        Args:
            invite: The invite.
            condition: What the item at its key must satisfy.

        Raises:
            webbpulse.dynamodb.ConditionFailed: When it does not.
        """
        item = {**invite.model_dump(mode="json", exclude_none=True), **_key(invite.org_id, invite.invite_id)}
        await asyncio.to_thread(self._repository.put, item, condition=condition)

    async def _delete(self, org_id: OrgId, invite_id: str, condition: ConditionBase) -> bool:
        """Delete an invite under a condition.

        Args:
            org_id: The org.
            invite_id: The invite's id.
            condition: What the item must satisfy.

        Returns:
            False when it did not.
        """
        try:
            await asyncio.to_thread(self._repository.delete, _key(org_id, invite_id), condition=condition)
        except ConditionFailed:
            return False
        return True

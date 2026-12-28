"""Reads the links staging mails to this run out of the store-only `flagvane-staging@webbpulse.com` inbox.

PLAT-957 stores every message to that address, `+tag` forms included, as one S3 object and
forwards none of them. The deploy role reads them through a role that can only list and get
under the inbox's prefix.

A message counts only when it is addressed to one address alone, one this run made up with a
random tag, and comes from the product's own sender. Nothing is taken from any other message.
The bodies and links hold live tokens and the repository's logs are public, so no error or
`repr` here carries either.
"""

import re
import secrets
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from email import message_from_bytes
from email.message import Message
from email.utils import getaddresses
from typing import Final, NotRequired, Protocol, TypedDict
from urllib.parse import parse_qs, urlsplit

INBOX_LOCAL_PART: Final = "flagvane-staging"
INBOX_DOMAIN: Final = "webbpulse.com"
INBOX_REGION: Final = "us-west-2"
INBOX_BUCKET: Final = "webbpulse-mail-inbound-007773500034"
INBOX_PREFIX: Final = "test-inbox/flagvane-staging/"
READER_ROLE_ARN: Final = "arn:aws:iam::007773500034:role/webbpulse-mail-test-inbox-flagvane-staging"

VERIFY_LINK_PATH: Final = "/verify-email"
"""The console page a verification mail links to, with the token in the `token` query parameter."""

INVITE_LINK_PATH: Final = "/invites"
"""The console page an invite mail links to, with the token as the fragment."""

POLL_ATTEMPTS: Final = 36
"""How many times the inbox is listed before a message counts as missing."""

POLL_SECONDS: Final = 5.0
"""How long to wait between those listings."""

_TAG_UNSAFE: Final = re.compile(r"[^a-z0-9]+")
_SESSION_UNSAFE: Final = re.compile(r"[^\w+=,.@-]+", re.ASCII)
_URL: Final = re.compile(r"https://[^\s<>\"]+")


class MailNotFoundError(AssertionError):
    """The inbox never received the message this run waited for."""


class StoredMessage(TypedDict):
    """The fields of a listed S3 object the inbox reads."""

    Key: str
    LastModified: datetime


class MessagePage(TypedDict):
    """The fields of an S3 listing the inbox reads."""

    Contents: NotRequired[list[StoredMessage]]
    NextContinuationToken: NotRequired[str]


class MessageBody(Protocol):
    """An S3 object's body."""

    def read(self) -> bytes:
        """Read the whole object.

        Returns:
            Its bytes.
        """
        ...


class MessageObject(TypedDict):
    """The field of a fetched S3 object the inbox reads."""

    Body: MessageBody


class InboxClient(Protocol):
    """The S3 calls the inbox makes, as a boto3 S3 client offers them."""

    def list_objects_v2(self, *, Bucket: str, Prefix: str, ContinuationToken: str = ...) -> MessagePage:  # noqa: N803
        """List one page of objects.

        Args:
            Bucket: The bucket.
            Prefix: The key prefix.
            ContinuationToken: Where the previous page ended; left out for the first.

        Returns:
            The page.
        """
        ...

    def get_object(self, *, Bucket: str, Key: str) -> MessageObject:  # noqa: N803
        """Fetch one object.

        Args:
            Bucket: The bucket.
            Key: The object's key.

        Returns:
            The object.
        """
        ...


class RoleCredentials(TypedDict):
    """The credentials STS answers for an assumed role."""

    AccessKeyId: str
    SecretAccessKey: str
    SessionToken: str


class AssumedRole(TypedDict):
    """The field of an STS answer the inbox reads."""

    Credentials: RoleCredentials


class RoleClient(Protocol):
    """The STS call the inbox makes, as a boto3 STS client offers it."""

    def assume_role(self, *, RoleArn: str, RoleSessionName: str) -> AssumedRole:  # noqa: N803
        """Assume a role.

        Args:
            RoleArn: The role.
            RoleSessionName: The session's name.

        Returns:
            The role's credentials.
        """
        ...


def reader_credentials(client: RoleClient, run_id: str) -> RoleCredentials:
    """Assume the role that reads this product's inbox and nothing else.

    Args:
        client: An STS client signed in as the deploy role.
        run_id: The run's id, which names the session.

    Returns:
        The reader's credentials.
    """
    name = _SESSION_UNSAFE.sub("-", f"flagvane-e2e-{run_id}")[:64]
    return client.assume_role(RoleArn=READER_ROLE_ARN, RoleSessionName=name)["Credentials"]


def run_address(run_id: str) -> str:
    """Make up an inbox address no other run or person can know.

    Args:
        run_id: The run's id, kept in the tag so a stored message can be traced to its run.

    Returns:
        A `+tag` form of the inbox's address, within the 64 characters a local part allows.
    """
    run = _TAG_UNSAFE.sub("-", run_id.lower()).strip("-")[-24:].strip("-")
    return f"{INBOX_LOCAL_PART}+{run}-{secrets.token_hex(8)}@{INBOX_DOMAIN}"


@dataclass(frozen=True)
class MailedLink:
    """A link out of a message to this run.

    Attributes:
        url: The link, kept out of `repr` because it holds a live token.
    """

    url: str = field(repr=False)


def _addresses(message: Message, header: str) -> list[str]:
    """The addresses every occurrence of a header names, in lower case.

    Args:
        message: The message.
        header: The header's name.

    Returns:
        The addresses.
    """
    values = [str(value) for value in message.get_all(header, [])]
    return [address.lower() for _, address in getaddresses(values)]


def _plain_text(message: Message) -> str:
    """The message's plain-text parts, decoded.

    Args:
        message: The message.

    Returns:
        The text, empty when there is none.
    """
    parts: list[str] = []
    for part in message.walk():
        if part.get_content_type() == "text/plain":
            payload = part.get_payload(decode=True)
            if isinstance(payload, bytes):
                parts.append(payload.decode("utf-8", errors="replace"))
    return "\n".join(parts)


def _carries_token(url: str, origin: str, path: str) -> bool:
    """Whether a URL is the console page a mail should link to, with a token where that page reads it.

    Args:
        url: The URL.
        origin: The console's origin.
        path: The page's path.

    Returns:
        True for exactly that page with exactly one token.
    """
    parts = urlsplit(url)
    if f"{parts.scheme}://{parts.netloc}" != origin or parts.path != path:
        return False
    if path == INVITE_LINK_PATH:
        return bool(parts.fragment) and not parts.query
    query: Mapping[str, list[str]] = parse_qs(parts.query)
    return not parts.fragment and set(query) == {"token"} and len(query["token"]) == 1


def link_for_run(raw: bytes, *, address: str, web_origin: str, path: str) -> MailedLink | None:
    """Take the link to one console page out of a stored message, if the message is this run's.

    Args:
        raw: The message as SES stored it.
        address: The run's address the message must be to, alone.
        web_origin: The console's origin, which the link must be on and whose host sends the mail.
        path: The page the link must open.

    Returns:
        The link, or `None` for a message to anyone else, from anyone else, copied to anyone, or
        without exactly one such link.
    """
    message = message_from_bytes(raw)
    sender = f"no-reply@{urlsplit(web_origin).hostname}"
    if _addresses(message, "To") != [address.lower()] or _addresses(message, "From") != [sender]:
        return None
    if _addresses(message, "Cc") or _addresses(message, "Bcc"):
        return None
    urls = {url for url in _URL.findall(_plain_text(message)) if _carries_token(url, web_origin, path)}
    return MailedLink(urls.pop()) if len(urls) == 1 else None


@dataclass(frozen=True)
class MailInbox:
    """The inbox as one run sees it.

    Attributes:
        client: An S3 client signed in as the inbox's reader.
        web_origin: The console's origin, with no trailing slash.
        since: When the run started; older messages are never fetched.
        attempts: How many times to list the inbox before giving up.
        pause: Called between listings.
    """

    client: InboxClient
    web_origin: str
    since: datetime
    attempts: int = POLL_ATTEMPTS
    pause: Callable[[], None] = lambda: time.sleep(POLL_SECONDS)

    def wait_for_link(self, address: str, path: str) -> MailedLink:
        """Wait for the message to one of this run's addresses that links to a console page.

        Args:
            address: The address, from `run_address`.
            path: The page, `VERIFY_LINK_PATH` or `INVITE_LINK_PATH`.

        Returns:
            The link.

        Raises:
            MailNotFoundError: When no such message arrives in time.
        """
        seen: set[str] = set()
        for attempt in range(self.attempts):
            if attempt:
                self.pause()
            for key in self._new_keys(seen):
                seen.add(key)
                raw = self.client.get_object(Bucket=INBOX_BUCKET, Key=key)["Body"].read()
                link = link_for_run(raw, address=address, web_origin=self.web_origin, path=path)
                if link is not None:
                    return link
        msg = f"No message to {address} linking to {path} arrived in {self.attempts} reads of the inbox."
        raise MailNotFoundError(msg)

    def _new_keys(self, seen: set[str]) -> Iterator[str]:
        """List the messages stored since the run started that have not been read yet.

        Args:
            seen: The keys already read.

        Yields:
            Each new key.
        """
        page = self.client.list_objects_v2(Bucket=INBOX_BUCKET, Prefix=INBOX_PREFIX)
        while True:
            for stored in page.get("Contents", []):
                if stored["LastModified"] >= self.since and stored["Key"] not in seen:
                    yield stored["Key"]
            token = page.get("NextContinuationToken")
            if not token:
                return
            page = self.client.list_objects_v2(Bucket=INBOX_BUCKET, Prefix=INBOX_PREFIX, ContinuationToken=token)

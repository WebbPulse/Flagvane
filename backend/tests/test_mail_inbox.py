"""The staging inbox yields only links mailed to this run, and never shows a token."""

import io
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import pytest
from playwright.sync_api import Error

from e2e.console.emailed_link_pages import EmailedLinkError, private_step
from e2e.mail_inbox import (
    INBOX_BUCKET,
    INBOX_PREFIX,
    INVITE_LINK_PATH,
    READER_ROLE_ARN,
    VERIFY_LINK_PATH,
    AssumedRole,
    MailInbox,
    MailNotFoundError,
    MessageObject,
    MessagePage,
    link_for_run,
    reader_credentials,
    run_address,
)

ORIGIN = "https://staging.flagvane.dev"
SENDER = "Flagvane <no-reply@staging.flagvane.dev>"
ADDRESS = "flagvane-staging+1-1-abc@webbpulse.com"
OTHER_ADDRESS = "flagvane-staging+2-1-def@webbpulse.com"
LIVE_PART = "live-token-value"
VERIFY_LINK = f"{ORIGIN}/verify-email?token={LIVE_PART}"
INVITE_LINK = f"{ORIGIN}/invites#a.b.{LIVE_PART}"
START = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)


def _mail(
    link: str = VERIFY_LINK, *, to: str = ADDRESS, sender: str = SENDER, extra: dict[str, str] | None = None
) -> bytes:
    """A stored message in the shape the shared email layout renders."""
    message = EmailMessage()
    message["From"] = sender
    message["To"] = to
    for name, value in (extra or {}).items():
        message[name] = value
    message.set_content(f"Confirm your email address\n\n{link}\n\nQuestions? https://flagvane.dev/docs\n")
    message.add_alternative(f'<a href="{link}">Confirm</a>', subtype="html")
    return message.as_bytes()


@dataclass
class StubInbox:
    """An S3 client over pages of stored messages, each arriving at a given listing."""

    pages: list[dict[str, tuple[datetime, bytes]]]
    fetched: list[str] = field(default_factory=list)
    listings: int = 0

    def list_objects_v2(self, *, Bucket: str, Prefix: str, ContinuationToken: str = "0") -> MessagePage:  # noqa: N803
        """Answer the page the token names."""
        assert (Bucket, Prefix) == (INBOX_BUCKET, INBOX_PREFIX)
        self.listings += 1
        index = int(ContinuationToken)
        page: MessagePage = {
            "Contents": [{"Key": key, "LastModified": stored} for key, (stored, _) in self.pages[index].items()]
        }
        if index + 1 < len(self.pages):
            page["NextContinuationToken"] = str(index + 1)
        return page

    def get_object(self, *, Bucket: str, Key: str) -> MessageObject:  # noqa: N803
        """Answer one message and record the read."""
        assert Bucket == INBOX_BUCKET
        self.fetched.append(Key)
        return {"Body": io.BytesIO(next(page[Key][1] for page in self.pages if Key in page))}


@dataclass
class StubRoles:
    """An STS client recording the role asked for."""

    asked: list[tuple[str, str]] = field(default_factory=list)

    def assume_role(self, *, RoleArn: str, RoleSessionName: str) -> AssumedRole:  # noqa: N803
        """Answer fixed credentials."""
        self.asked.append((RoleArn, RoleSessionName))
        return {"Credentials": {"AccessKeyId": "id", "SecretAccessKey": "key", "SessionToken": "session"}}


def _inbox(client: StubInbox, attempts: int = 2) -> MailInbox:
    """An inbox over a stub that never really waits."""
    return MailInbox(client, ORIGIN, since=START, attempts=attempts, pause=lambda: None)


@pytest.mark.parametrize(("link", "path"), [(VERIFY_LINK, VERIFY_LINK_PATH), (INVITE_LINK, INVITE_LINK_PATH)])
def test_link_is_taken_from_a_message_to_the_run(link: str, path: str) -> None:
    found = link_for_run(_mail(link), address=ADDRESS, web_origin=ORIGIN, path=path)

    assert found is not None
    assert found.url == link
    assert LIVE_PART not in repr(found)


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(_mail(to=OTHER_ADDRESS), id="another run"),
        pytest.param(_mail(to=f"{ADDRESS}, {OTHER_ADDRESS}"), id="two recipients"),
        pytest.param(_mail(extra={"Cc": OTHER_ADDRESS}), id="copied"),
        pytest.param(_mail(extra={"Bcc": OTHER_ADDRESS}), id="blind copied"),
        pytest.param(_mail(sender="no-reply@example.com"), id="another sender"),
        pytest.param(_mail(f"https://example.com/verify-email?token={LIVE_PART}"), id="another host"),
        pytest.param(_mail(f"{ORIGIN}@example.com/verify-email?token={LIVE_PART}"), id="host after userinfo"),
        pytest.param(_mail(f"{ORIGIN}/reset-password?token={LIVE_PART}"), id="another page"),
        pytest.param(_mail(f"{VERIFY_LINK}&next=x"), id="extra parameter"),
        pytest.param(_mail(f"{VERIFY_LINK}\n{VERIFY_LINK}2"), id="two links"),
    ],
)
def test_link_is_not_taken_from_any_other_message(raw: bytes) -> None:
    assert link_for_run(raw, address=ADDRESS, web_origin=ORIGIN, path=VERIFY_LINK_PATH) is None


def test_wait_reads_every_page_and_skips_messages_from_before_the_run() -> None:
    old = START - timedelta(seconds=1)
    client = StubInbox([{"old": (old, _mail()), "other": (START, _mail(to=OTHER_ADDRESS))}, {"mine": (START, _mail())}])

    assert _inbox(client).wait_for_link(ADDRESS, VERIFY_LINK_PATH).url == VERIFY_LINK
    assert client.fetched == ["other", "mine"]


def test_missing_message_is_reported_without_what_was_read() -> None:
    client = StubInbox([{"other": (START, _mail(to=OTHER_ADDRESS))}])

    with pytest.raises(MailNotFoundError) as failure:
        _inbox(client, attempts=3).wait_for_link(ADDRESS, VERIFY_LINK_PATH)

    assert client.listings == 3
    assert client.fetched == ["other"]
    assert LIVE_PART not in str(failure.value)
    assert OTHER_ADDRESS not in str(failure.value)


def test_run_addresses_are_unguessable_tags_of_the_inbox() -> None:
    first, second = run_address("12345678901_1"), run_address("12345678901_1")

    assert first != second
    assert first.startswith("flagvane-staging+12345678901-1-")
    assert first.endswith("@webbpulse.com")
    assert len(run_address("Run/" * 40).partition("@")[0]) <= 64


def test_reader_role_is_assumed_under_the_runs_name() -> None:
    client = StubRoles()

    assert reader_credentials(client, "123 1")["SessionToken"] == "session"
    assert client.asked == [(READER_ROLE_ARN, "flagvane-e2e-123-1")]


@pytest.mark.parametrize("error", [Error(f"goto {VERIFY_LINK}"), AssertionError(VERIFY_LINK)])
def test_failed_browser_step_withholds_the_link(error: Exception) -> None:
    with pytest.raises(EmailedLinkError) as failure, private_step("Opening the link"):
        raise error

    assert "Opening the link" in str(failure.value)
    assert LIVE_PART not in str(failure.value)
    assert failure.value.__suppress_context__

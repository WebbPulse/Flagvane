"""Cold start hygiene for the API function.

Everything the entrypoint does before uvicorn binds runs inside the Lambda init phase of
every cold start. Importing ``app.main`` builds no application, so the entrypoint builds
exactly one; booting opens no socket and reaches no AWS service, except for the one read with
which a deployed function checks its rate-limits table; and the Stripe SDK stays unimported until
a billing route first calls Stripe.
"""

import base64
import json
import os
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI

from app import main

BACKEND = Path(__file__).resolve().parents[1]

IDENTITY_ENVIRONMENT = {
    "IDENTITY_ENABLED": "true",
    "IDENTITY_TABLE_PREFIX": "flagvane-test",
    "DYNAMODB_TABLE_PREFIX": "flagvane-test",
    "RATE_LIMITS_TABLE": "flagvane-test-rate-limits",
    "IDENTITY_ENVIRONMENT": "test",
    "IDENTITY_ISSUER": "http://testserver/api/auth",
    "IDENTITY_AUDIENCE": "flagvane-test-api",
    "IDENTITY_SIGNING_KEY_ARNS": '["arn:aws:kms:us-west-2:111122223333:key/aaaaaaaa-1111-1111-1111-aaaaaaaaaaaa"]',
    "IDENTITY_SIGNER": "kms",
    "IDENTITY_PASSWORD_BREACH_CHECK": "false",
    "IDENTITY_EMAIL_FROM": "no-reply@flagvane.test",
    "IDENTITY_DEVICE_GRANT_ENABLED": "true",
    "IDENTITY_DEVICE_CLIENTS": '{"flagvane-cli": "Flagvane CLI"}',
    "IDENTITY_DEVICE_SCOPES_SUPPORTED": '["data:read", "data:write"]',
    "IDENTITY_TOTP_MASTER_KEY": base64.b64encode(bytes(range(32))).decode("ascii"),
    "AWS_LAMBDA_FUNCTION_NAME": "flagvane-test-api",
    "AWS_DEFAULT_REGION": "us-west-2",
    "AWS_ACCESS_KEY_ID": "testing",
    "AWS_SECRET_ACCESS_KEY": "testing",
}
"""A deployed function's environment, with the identity routes and device login on."""

BOOT_PROBE = """
import json, socket, sys
import botocore.client

calls = []

def refuse_connect(self, address):
    calls.append(f"socket {address!r}")
    raise OSError("network refused during boot")

def refuse_api_call(self, operation_name, api_params):
    calls.append(f"{self.meta.service_model.service_name}.{operation_name}")
    raise RuntimeError("AWS refused during boot")

socket.socket.connect = refuse_connect
botocore.client.BaseClient._make_api_call = refuse_api_call

import app.main
built_at_import = app.main.default_app.cache_info().currsize

from app import entrypoint
served = []
entrypoint.run_uvicorn = served.append
entrypoint.main()

print(json.dumps({
    "calls": calls,
    "built_at_import": built_at_import,
    "served": len(served),
    "stripe_imported": "stripe" in sys.modules,
}))
"""


def _boot(environment: dict[str, str]) -> dict[str, object]:
    """Boot the entrypoint in a fresh interpreter with AWS and the network refused.

    Args:
        environment: Variables layered over this process's environment.

    Returns:
        What the boot recorded: the refused calls, whether importing ``app.main`` built an
        application, how many applications were served and whether Stripe was imported.
    """
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", BOOT_PROBE],
        cwd=BACKEND,
        env={**os.environ, **environment},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    recorded: dict[str, object] = json.loads(result.stdout.strip().splitlines()[-1])
    return recorded


def test_booting_builds_one_application_and_only_checks_the_rate_limits_table() -> None:
    """With identity and device login on, the boot builds once, reads DynamoDB once and skips Stripe."""
    recorded = _boot(IDENTITY_ENVIRONMENT)

    assert recorded == {"calls": ["dynamodb.GetItem"], "built_at_import": 0, "served": 1, "stripe_imported": False}


def test_booting_without_identity_calls_nothing() -> None:
    """The default local configuration boots the same way."""
    recorded = _boot({"AWS_DEFAULT_REGION": "us-west-2"})

    assert recorded == {"calls": [], "built_at_import": 0, "served": 1, "stripe_imported": False}


def test_module_app_is_the_default_application() -> None:
    """``app.main:app``, which uvicorn serves locally, answers the one default application."""
    application = main.app

    assert isinstance(application, FastAPI)
    assert application is main.default_app()

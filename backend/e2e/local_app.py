"""The API as the local end-to-end stack serves it, with the gateway's token check done in process.

Deployed, API Gateway verifies an access token before the function sees the request. A local stack
has no gateway, so this module wraps the application in the shared `LocalAuthorizerMiddleware`. It
lives beside the suite rather than in `app`, which is all the release zip carries, and its factory
raises instead of returning an application anywhere but on a local stack.
"""

from typing import Final

from webbpulse.identity import LocalAuthorizerMiddleware

from app.config import get_settings
from app.identity import build_identity_settings
from app.main import create_app

LOCAL: Final = "local"
"""The one environment this module serves."""


class NotLocalError(RuntimeError):
    """The local stack's application was asked for outside a local stack."""


def build_local_app() -> LocalAuthorizerMiddleware:
    """Build the API behind the in-process token check, for ``uvicorn --factory``.

    The application and the issuer each name an environment, and both must be local.

    Returns:
        The ASGI application.

    Raises:
        NotLocalError: When the application's environment is not local, unset included.
        ValueError: When the issuer's environment is not local.
    """
    settings = get_settings()
    if settings.environment != LOCAL:
        msg = f"The local end-to-end application refuses environment {settings.environment!r}."
        raise NotLocalError(msg)
    return LocalAuthorizerMiddleware(create_app(), build_identity_settings())

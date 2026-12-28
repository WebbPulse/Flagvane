"""Process entrypoint run by ``run.sh`` under the Lambda Web Adapter."""

from webbpulse.composition import configure_logging
from webbpulse.lambda_entry import run_uvicorn

from app.config import get_settings
from app.main import create_app


def main() -> None:
    """Send the application's logs to stdout as JSON, then serve the API with uvicorn.

    Logging is configured before the application is built, so a failed cold start is logged in
    the same format. Without it only warnings reach CloudWatch, as bare text with no level.
    """
    settings = get_settings()
    configure_logging(settings, service=settings.service_name)
    run_uvicorn(create_app())


if __name__ == "__main__":
    main()

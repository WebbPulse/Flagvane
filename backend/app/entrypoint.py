"""Process entrypoint run by ``run.sh`` under the Lambda Web Adapter."""

from webbpulse.lambda_entry import run_uvicorn

from app.main import create_app


def main() -> None:
    """Serve the API with uvicorn on the port the Web Adapter expects."""
    run_uvicorn(create_app())


if __name__ == "__main__":
    main()

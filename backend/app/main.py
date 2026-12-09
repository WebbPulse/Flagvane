"""The Flagvane FastAPI application and its health route."""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from app.config import get_settings


class Health(BaseModel):
    """Body of the health check.

    Attributes:
        status: Always ``ok`` when the process can answer.
        service: Logical service name of the answering process.
        environment: Deployment the process belongs to.
    """

    status: Literal["ok"]
    service: str
    environment: str


def create_app() -> FastAPI:
    """Build the Flagvane API application.

    Returns:
        The application with every route registered.
    """
    settings = get_settings()
    application = FastAPI(title="Flagvane API", docs_url=None, redoc_url=None)

    @application.get("/health")
    def health() -> Health:
        """Answer the deploy smoke, the readiness check and the warm ping.

        Returns:
            The health body naming the service and its environment.
        """
        return Health(status="ok", service=settings.service_name, environment=settings.environment)

    return application


app = create_app()

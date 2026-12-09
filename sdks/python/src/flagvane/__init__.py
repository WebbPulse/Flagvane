"""Python SDK for Flagvane feature flags and experiments.

``FlagvaneClient`` and ``AsyncFlagvaneClient`` poll an environment's config snapshot and evaluate
flags locally with the standard library only. The OpenFeature provider lives in
``flagvane.openfeature`` and needs the ``flagvane[openfeature]`` extra; it is never imported here.
"""

from flagvane._version import __version__
from flagvane.async_client import AsyncFlagvaneClient
from flagvane.client import FlagvaneClient
from flagvane.details import ErrorCode, EvaluationDetails
from flagvane.evaluation import EvaluationContext, JSONValue, Reason
from flagvane.snapshot import Snapshot, SnapshotError, parse_snapshot
from flagvane.transport import (
    AsyncTransport,
    HttpRequest,
    HttpResponse,
    ThreadedAsyncTransport,
    Transport,
    TransportError,
    UrllibTransport,
)

__all__ = [
    "AsyncFlagvaneClient",
    "AsyncTransport",
    "ErrorCode",
    "EvaluationContext",
    "EvaluationDetails",
    "FlagvaneClient",
    "HttpRequest",
    "HttpResponse",
    "JSONValue",
    "Reason",
    "Snapshot",
    "SnapshotError",
    "ThreadedAsyncTransport",
    "Transport",
    "TransportError",
    "UrllibTransport",
    "__version__",
    "parse_snapshot",
]

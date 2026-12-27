"""The usage reporter: sends each metered org's counted evaluations to Stripe, hourly.

An EventBridge schedule invokes ``handler`` on the ``usage-reporter`` worker Lambda at quarter
past every hour. It runs the shared ``webbpulse.billing.metering.report_usage_handler`` over the
hourly counters ``app.usage`` writes: the last three closed hours, for every org on the
directory's ``METERED`` list, one ``flag_evaluations`` meter event per org and hour. The event's
identifier is ``<org_id>:flag.evaluations:<hour>`` and a progress item in the directory records
each org once sent, so a re-run, or a retry of a failed run, sends nothing twice.

The Stripe API key is read from SSM on the first run. Until it is configured the reporter logs
that and returns without sending anything or failing.
"""

import asyncio
import os
from collections.abc import Callable, Mapping
from functools import cache

from botocore.exceptions import BotoCoreError, ClientError
from webbpulse.billing.metering import (
    MeterEventGateway,
    MeteringRuntime,
    ReportSummary,
    StripeMeterEventGateway,
    report_usage_handler,
)
from webbpulse.billing.stripe import WEBHOOK_SECRET_PARAMETER_ENV, SsmParameterClient, load_billing_stripe_settings
from webbpulse.integrations.stripe import StripeNotConfigured, stripe_client
from webbpulse.logging import get_logger
from webbpulse.tenancy.store import DynamoOrgDirectory

from app.config import get_settings
from app.tables import physical_repository
from app.usage import METERS, usage_counter

_log = get_logger(__name__)


def build_meter_gateway(
    *, environ: Mapping[str, str] | None = None, ssm_client: SsmParameterClient | None = None
) -> MeterEventGateway:
    """Build the Stripe meter event gateway from the Stripe API key in SSM.

    The reporter inherits the API's environment, which also names the webhook signing secret's
    parameter. That name is dropped before loading, so the reporter reads only the API key and its
    role needs no access to the signing secret.

    Args:
        environ: The environment naming the parameters; ``os.environ`` by default.
        ssm_client: The SSM client to read with; a boto3 client by default.

    Returns:
        The gateway.

    Raises:
        StripeNotConfigured: When a Stripe parameter is unset, missing, unreadable or invalid.
    """
    source = os.environ if environ is None else environ
    reporter_environ = {name: value for name, value in source.items() if name != WEBHOOK_SECRET_PARAMETER_ENV}
    try:
        settings = load_billing_stripe_settings(environ=reporter_environ, ssm_client=ssm_client)
    except (BotoCoreError, ClientError) as exc:
        msg = "the Stripe parameters could not be read"
        raise StripeNotConfigured(msg) from exc
    return StripeMeterEventGateway(stripe_client(settings))


@cache
def deployed_runtime() -> MeteringRuntime:
    """Build the reporter's dependencies over the configured tables, once per container.

    Returns:
        The metering runtime.

    Raises:
        StripeNotConfigured: When the Stripe parameters are not usable yet; nothing is cached,
            so the next run tries again.
    """
    settings = get_settings()
    flags = physical_repository(settings.flags_table)
    return MeteringRuntime(
        counter=usage_counter(flags),
        directory=DynamoOrgDirectory(physical_repository(settings.directory_table), flags),
        gateway=build_meter_gateway(),
        meters=METERS,
    )


async def report_usage(event: Mapping[str, object], runtime: Callable[[], MeteringRuntime]) -> ReportSummary | None:
    """Report the closed hours' evaluations to Stripe, or do nothing while Stripe is not configured.

    Args:
        event: The scheduler event; a ``window_start`` ISO time reports that one hour instead.
        runtime: Builds the reporter's dependencies.

    Returns:
        What the run did, or None when Stripe is not configured.

    Raises:
        UsageReportIncomplete: When any send failed; the next run retries it.
    """
    try:
        built = runtime()
    except StripeNotConfigured:
        _log.warning("Stripe is not configured, so no usage was reported.")
        return None
    summary = await report_usage_handler(event, None, runtime=built)
    _log.info("Reported usage to Stripe.", extra={"summary": summary.model_dump()})
    return summary


def handler(event: Mapping[str, object], context: object) -> dict[str, object]:
    """The worker Lambda's entry point.

    Args:
        event: The EventBridge scheduler event.
        context: The Lambda context, unused.

    Returns:
        The run's summary, or ``{"configured": False}`` while Stripe is not configured.
    """
    del context
    summary = asyncio.run(report_usage(event, deployed_runtime))
    if summary is None:
        return {"configured": False}
    return summary.model_dump()

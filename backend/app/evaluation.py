"""Server-side flag evaluation with the SDKs' own engine.

The API does not reimplement evaluation. It renders the stored flag, and every flag its
prerequisites reach, as the snapshot schema's flag configs and hands them to
``flagvane.evaluation.evaluate``, the engine both SDKs run locally and the shared conformance
fixtures pin. A server evaluation and a local SDK evaluation of the same config therefore
agree on hashing, bucketing, rule semantics, reasons and error codes. The one exception is
time: ``app.matching`` gives all ``matches`` clauses of one evaluation, prerequisites included,
one CPU time budget, and an evaluation that overruns it is an ``ERROR`` with ``MALFORMED_FLAG``.

Every ``ERROR`` result writes one warning log line and one `EVALUATION_ERRORS_METRIC` count. Both
name the error code; neither carries the flag's configuration, its value or the context.
"""

import asyncio
from collections.abc import Iterable
from typing import Final, Protocol

from flagvane.evaluation import ErrorCode, FlagConfig, evaluate
from pydantic import JsonValue
from webbpulse.logging import get_logger
from webbpulse.metrics import emit, metrics_enabled_from_env
from webbpulse.tenancy.core import OrgContext

from app.matching import install_bounded_matches, match_budget
from app.models import Evaluation, Flag, FlagEnvironment
from app.snapshot import flag_config
from app.store import NotFoundError

MAX_PREREQUISITE_FLAGS: Final = 100
"""The most prerequisite flags one evaluation loads; the rest are treated as missing, so unmet."""

METRICS_NAMESPACE: Final = "Flagvane/Evaluation"
"""The CloudWatch namespace of the evaluation metrics."""

EVALUATION_ERRORS_METRIC: Final = "EvaluationErrors"
"""The count of evaluations that answered ``ERROR``, dimensioned by ``ErrorCode``."""

_log = get_logger(__name__)

install_bounded_matches()


class FlagSource(Protocol):
    """Where the evaluator reads flags from; `app.store.FlagStore` is one."""

    async def get_flag_in_environment(
        self, ctx: OrgContext, project_key: str, flag_key: str, environment_key: str
    ) -> tuple[Flag, FlagEnvironment]:
        """Read a flag and its configuration in one environment.

        Args:
            ctx: The org context.
            project_key: The project.
            flag_key: The flag.
            environment_key: The environment.

        Returns:
            The flag and its configuration in the environment.

        Raises:
            NotFoundError: When the project, environment or flag does not exist.
        """
        ...


def _prerequisite_keys(configs: Iterable[FlagConfig]) -> list[str]:
    """List the prerequisite keys of some flags, first occurrence first.

    Args:
        configs: The flag configs.

    Returns:
        The distinct prerequisite keys.
    """
    keys = [prerequisite["key"] for config in configs for prerequisite in config.get("prerequisites", [])]
    return list(dict.fromkeys(keys))


def _record_error(ctx: OrgContext, environment_key: str, flag_key: str, error_code: ErrorCode) -> None:
    """Log one ``ERROR`` result and count it by error code.

    The metric's only dimension is the error code, a closed set, so its cardinality stays fixed.

    Args:
        ctx: The org context evaluated in.
        environment_key: The environment evaluated in.
        flag_key: The flag evaluated.
        error_code: Why the evaluation failed.
    """
    _log.warning(
        "A flag evaluation returned an error.",
        extra={
            "event": "evaluation.error",
            "org_id": ctx.org_id,
            "environment_key": environment_key,
            "flag_key": flag_key,
            "error_code": error_code,
        },
    )
    emit(
        namespace=METRICS_NAMESPACE,
        metrics={EVALUATION_ERRORS_METRIC: 1},
        dimensions={"ErrorCode": error_code},
        enabled=metrics_enabled_from_env(),
    )


class FlagEvaluator:
    """Evaluates stored flags for a context in one environment."""

    def __init__(self, source: FlagSource) -> None:
        """Bind the evaluator to the flags it reads.

        Args:
            source: The flag source.
        """
        self._source = source

    async def _config(
        self, ctx: OrgContext, project_key: str, environment_key: str, flag_key: str
    ) -> tuple[FlagConfig, int] | None:
        """Render one live flag's config in an environment.

        Args:
            ctx: The org context.
            project_key: The project.
            environment_key: The environment.
            flag_key: The flag.

        Returns:
            The flag config and its configuration version, or ``None`` when the flag does not
            exist or is archived.
        """
        try:
            flag, configuration = await self._source.get_flag_in_environment(
                ctx, project_key, flag_key, environment_key
            )
        except NotFoundError:
            return None
        if flag.archived:
            return None
        return flag_config(flag, configuration), configuration.version

    async def _prerequisites(
        self, ctx: OrgContext, project_key: str, environment_key: str, root: FlagConfig
    ) -> dict[str, FlagConfig]:
        """Load every live flag the root's prerequisite chains reach, level by level.

        Each level's flags are read in parallel. A missing or archived prerequisite is left
        out, which the engine treats as unmet; a cycle stops loading and the engine reports it.

        Args:
            ctx: The org context.
            project_key: The project.
            environment_key: The environment.
            root: The flag being evaluated.

        Returns:
            Flag configs keyed by flag key, the root included.
        """
        loaded: dict[str, FlagConfig] = {root["key"]: root}
        visited: set[str] = {root["key"]}
        frontier: list[FlagConfig] = [root]
        while frontier:
            pending = [key for key in _prerequisite_keys(frontier) if key not in visited]
            pending = pending[: max(MAX_PREREQUISITE_FLAGS + 1 - len(visited), 0)]
            visited.update(pending)
            results = await asyncio.gather(*(self._config(ctx, project_key, environment_key, key) for key in pending))
            frontier = [result[0] for result in results if result is not None]
            loaded.update((config["key"], config) for config in frontier)
        return loaded

    async def evaluate(
        self,
        ctx: OrgContext,
        project_key: str,
        environment_key: str,
        flag_key: str,
        context: dict[str, JsonValue],
    ) -> Evaluation:
        """Evaluate a flag for a context, logging and counting an ``ERROR`` result.

        Args:
            ctx: The org context the SDK key belongs to.
            project_key: The project the key reads.
            environment_key: The environment the key reads.
            flag_key: The flag.
            context: The evaluation context.

        Returns:
            The engine's result: value, variation index, reason, rule id, error code and the
            unmet prerequisite, with the configuration version evaluated.

        Raises:
            NotFoundError: When the flag does not exist in the project or is archived.
        """
        rendered = await self._config(ctx, project_key, environment_key, flag_key)
        if rendered is None:
            msg = f"The flag {flag_key!r} does not exist."
            raise NotFoundError(msg)
        root, version = rendered
        flags = await self._prerequisites(ctx, project_key, environment_key, root)
        with match_budget():
            result = evaluate(root, context, {}, flags)
        if result.reason == "ERROR":
            _record_error(ctx, environment_key, flag_key, result.error_code or "GENERAL")
        return Evaluation(
            flag_key=flag_key,
            value=result.value,
            variation_index=result.variation_index,
            reason=result.reason,
            rule_id=result.rule_id,
            error_code=result.error_code,
            prerequisite_key=result.prerequisite_key,
            flag_version=version,
        )

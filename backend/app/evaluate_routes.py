"""The management evaluation route: evaluate a flag for a context as a signed-in org member.

``POST /v1/orgs/{org_id}/projects/{project_key}/environments/{environment_key}/evaluate``
runs the same engine as the SDK key's ``POST /v1/evaluate``, so the CLI and the MCP server can
check what a flag serves without minting an SDK key. It needs only the ``data:read`` permission.
"""

from fastapi import APIRouter

from app.models import Evaluation, EvaluationRequest
from app.routes import PREFIX, EnvironmentKey, ProjectKey, Reader, Store
from app.sdk_routes import Evaluator

evaluate_router = APIRouter(prefix=PREFIX)


@evaluate_router.post(
    "/projects/{project_key}/environments/{environment_key}/evaluate",
    tags=["evaluation"],
)
async def evaluate_in_environment(  # noqa: PLR0913, PLR0917
    ctx: Reader,
    store: Store,
    evaluator: Evaluator,
    project_key: ProjectKey,
    environment_key: EnvironmentKey,
    body: EvaluationRequest,
) -> Evaluation:
    """Evaluate one flag for one context in an environment of the caller's org.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        evaluator: The flag evaluator.
        project_key: The project.
        environment_key: The environment.
        body: The flag key and the evaluation context.

    Returns:
        The served value, variation index, reason, rule id, error code and unmet prerequisite.

    Raises:
        NotFoundError: When the project or environment is unknown, or the flag does not exist
            in the project or is archived.
        ArchivedError: When the project or environment is archived.
    """
    await store.require_live_environment(ctx, project_key, environment_key)
    return await evaluator.evaluate(ctx, project_key, environment_key, body.flag_key, body.context)

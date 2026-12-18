"""Headers that carry the e2e suite through the staging access gate."""

from collections.abc import Callable, Mapping
from typing import Final

GATE_HEADER: Final = "x-origin-verify"
"""The header the staging access gate's authorizer reads its origin-verify secret from."""

GATE_PARAMETER_ENV: Final = "E2E_GATE_SSM_PARAMETER"
"""The variable naming the SSM SecureString that holds the origin-verify secret."""

ParameterReader = Callable[[str], str]
"""Reads the decrypted value of the SSM parameter it is given."""


def read_ssm_parameter(name: str) -> str:
    """Read and decrypt one SSM parameter with the ambient AWS credentials.

    Args:
        name: The parameter's name.

    Returns:
        The parameter's decrypted value.
    """
    import boto3  # noqa: PLC0415

    response = boto3.client("ssm").get_parameter(Name=name, WithDecryption=True)
    return str(response["Parameter"]["Value"])


def gate_headers(environ: Mapping[str, str], read_parameter: ParameterReader = read_ssm_parameter) -> dict[str, str]:
    """The headers every request to a gated API carries.

    Production and the local e2e run have no gate and leave ``E2E_GATE_SSM_PARAMETER`` unset, so
    they send no header and never import boto3.

    Args:
        environ: The environment to read ``E2E_GATE_SSM_PARAMETER`` from.
        read_parameter: Reads the decrypted origin-verify secret from SSM.

    Returns:
        ``{"x-origin-verify": <secret>}`` when the variable names a parameter, otherwise empty.
    """
    name = environ.get(GATE_PARAMETER_ENV, "").strip()
    if not name:
        return {}
    return {GATE_HEADER: read_parameter(name)}

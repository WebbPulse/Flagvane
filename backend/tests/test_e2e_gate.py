"""Tests for the headers that carry the e2e suite through the staging access gate."""

from e2e.gate import GATE_HEADER, gate_headers


def _refuse(name: str) -> str:
    """A parameter reader that fails the test if it is ever called.

    Args:
        name: The parameter the caller asked for.

    Raises:
        AssertionError: Always.
    """
    msg = f"read {name} with no gate configured"
    raise AssertionError(msg)


def test_no_parameter_means_no_header_and_no_read() -> None:
    """Without E2E_GATE_SSM_PARAMETER the suite sends nothing and reads nothing."""
    assert gate_headers({}, _refuse) == {}


def test_blank_parameter_is_treated_as_unset() -> None:
    """A blank E2E_GATE_SSM_PARAMETER, as an unset Environment variable renders, sends nothing."""
    assert gate_headers({"E2E_GATE_SSM_PARAMETER": "  "}, _refuse) == {}


def test_parameter_value_becomes_the_origin_verify_header() -> None:
    """A named parameter is read once and its value sent as x-origin-verify."""
    reads: list[str] = []

    def read(name: str) -> str:
        reads.append(name)
        return "secret-value"

    headers = gate_headers({"E2E_GATE_SSM_PARAMETER": " /flagvane-staging/gate "}, read)

    assert headers == {GATE_HEADER: "secret-value"}
    assert GATE_HEADER == "x-origin-verify"
    assert reads == ["/flagvane-staging/gate"]

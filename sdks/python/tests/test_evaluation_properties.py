"""Statistical and robustness properties of the evaluation engine."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Final

import pytest

from flagvane.evaluation import BUCKET_COUNT, evaluate

if TYPE_CHECKING:
    from flagvane.evaluation import FlagConfig

CONTEXT_COUNT: Final = 100_000
TOLERANCE: Final = 0.01


def _split_flag(salt: str, weights: list[int]) -> FlagConfig:
    """Build a flag whose fallthrough splits across one variation per weight.

    Args:
        salt: The flag's salt.
        weights: Weights in thousandths of a percent, summing to 100000.

    Returns:
        The flag config.
    """
    return {
        "key": "checkout-redesign",
        "on": True,
        "salt": salt,
        "variations": list(range(len(weights))),
        "fallthrough": {
            "rollout": {"variations": [{"variation": index, "weight": weight} for index, weight in enumerate(weights)]}
        },
    }


@pytest.mark.parametrize(
    ("salt", "weights"),
    [
        ("a1b2c3", [10_000, 30_000, 60_000]),
        ("pepper", [1_000, 99_000]),
    ],
)
def test_rollout_shares_land_within_one_percent(salt: str, weights: list[int]) -> None:
    """Over 100k synthetic contexts, each variation's share is within one point of its weight."""
    flag = _split_flag(salt, weights)
    served = Counter(
        evaluate(flag, {"targetingKey": f"user-{index}"}, {}, {}).variation_index for index in range(CONTEXT_COUNT)
    )
    for index, weight in enumerate(weights):
        assert abs(served[index] / CONTEXT_COUNT - weight / BUCKET_COUNT) <= TOLERANCE, (index, served)


def test_bucketing_is_stable_for_a_context() -> None:
    """The same context is always served the same variation."""
    flag = _split_flag("stable", [50_000, 50_000])
    first = evaluate(flag, {"targetingKey": "user-7"}, {}, {})
    assert all(evaluate(flag, {"targetingKey": "user-7"}, {}, {}) == first for _ in range(10))


def test_a_prerequisite_chain_too_deep_to_evaluate_is_an_error() -> None:
    """A chain deeper than the interpreter can recurse yields ERROR rather than raising."""
    depth = 5_000
    flags: dict[str, FlagConfig] = {
        f"flag-{index}": {
            "key": f"flag-{index}",
            "on": True,
            "salt": "",
            "variations": [False, True],
            "fallthrough": {"variation": 1},
            "prerequisites": [{"key": f"flag-{index + 1}", "variation": 1}],
        }
        for index in range(depth)
    }
    result = evaluate(flags["flag-0"], {"targetingKey": "user-1"}, {}, flags)
    assert (result.reason, result.error_code) == ("ERROR", "GENERAL")

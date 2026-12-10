"""Property tests for resource key validation."""

import string

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.models import ProjectCreate, is_valid_key

FIRST = string.ascii_letters + string.digits
REST = FIRST + "._-"


@given(st.text(alphabet=FIRST, min_size=1, max_size=1), st.text(alphabet=REST, max_size=127))
def test_every_key_in_the_alphabet_is_accepted(first: str, rest: str) -> None:
    """Every 1 to 128 character key of letters, digits, dots, underscores and hyphens led by one of the first two."""
    key = first + rest

    assert is_valid_key(key)
    assert ProjectCreate(key=key, name="n").key == key


@given(st.text(max_size=200))
def test_the_model_and_the_predicate_agree(key: str) -> None:
    """The request model accepts exactly the keys the predicate accepts."""
    try:
        ProjectCreate(key=key, name="n")
    except ValidationError:
        accepted = False
    else:
        accepted = True

    assert accepted == is_valid_key(key)


@given(st.text(min_size=1, max_size=128).filter(lambda key: any(char not in REST for char in key)))
def test_keys_outside_the_alphabet_are_refused(key: str) -> None:
    """A key with any character outside the alphabet, the ``#`` key delimiter included, is refused."""
    assert not is_valid_key(key)


@given(st.text(alphabet=REST, min_size=129, max_size=300))
def test_overlong_keys_are_refused(key: str) -> None:
    """A key longer than 128 characters is refused."""
    assert not is_valid_key(key)


@pytest.mark.parametrize("key", ["", "-a", ".a", "_a", "a#b", "a b", "a/b", "a\n"])
def test_known_bad_keys_are_refused(key: str) -> None:
    """Empty keys, keys led by punctuation, and keys with delimiters or whitespace are refused."""
    assert not is_valid_key(key)

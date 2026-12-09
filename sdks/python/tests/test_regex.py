"""The portable regular expression dialect accepted by the ``matches`` operator."""

from __future__ import annotations

import re
from typing import Final

import pytest

from flagvane.evaluation.regex import portable_source

ACCEPTED: Final = [
    "",
    "^user-[0-9]+$",
    "a.b",
    r"\d+\D\w\W\b\B",
    r"\n\r\t\f\v",
    r"\x41é",
    r"\^\$\\\.\*\+\?\(\)\[\]\{\}\|\/",
    "[a-z-]",
    "[-a]",
    r"[a\-z]",
    r"[^\]]",
    r"[\d_]",
    r"[\x41-\x5a]",
    "[$^{}()|.*+?]",
    "a{2}",
    "a{2,}",
    "a{2,3}?",
    "a*?b+?c??",
    "(?:a|b)*",
    "(a)(b)",
    "(?=a)a",
    "(?!b)a",
    "a||b",
    "x$|y",
    "café",
    "\U0001f600+",
]

REJECTED: Final = [
    "(?P<tier>pro)",
    "(?<tier>pro)",
    "(?i)pro",
    "(?<=p)ro",
    "(?<!p)ro",
    "(?#note)",
    "(?>a)",
    "(?(1)a)",
    r"(p)\1",
    r"\k<tier>",
    r"\-",
    r"\a",
    r"\A",
    r"\Z",
    r"\z",
    r"\s",
    r"\S",
    r"\0",
    r"\c1",
    r"\p{L}",
    r"\u{70}",
    r"\ud800",
    r"\x4",
    r"\u12",
    "\\",
    "a{,2}",
    "a{3,2}",
    "a{1001}",
    "a{2,1001}",
    "a{",
    "a{x}",
    "{2}",
    "*",
    "a**",
    "a*+",
    "^*",
    r"\b+",
    "(?=a)*",
    "(",
    "a)",
    "]",
    "}",
    "[]",
    "[^]",
    "[a",
    "[a-c-e]",
    "[a-]b-c]",
    r"[\d-z]",
    "[z-a]",
    "[[a]",
    "[a&&b]",
    "[a||b]",
    "[a~~b]",
    "[a--b]",
    r"[\s]",
    r"[\b]",
    r"[\q]",
    "x\ud800",
]


@pytest.mark.parametrize("pattern", ACCEPTED)
def test_accepts_portable_patterns(pattern: str) -> None:
    """Accept each pattern inside the dialect, and compile it.

    Args:
        pattern: A portable pattern.
    """
    source = portable_source(pattern)
    assert source is not None
    re.compile(source, re.ASCII | re.DOTALL)


@pytest.mark.parametrize("pattern", REJECTED)
def test_rejects_patterns_outside_the_dialect(pattern: str) -> None:
    """Reject each pattern outside the dialect.

    Args:
        pattern: A non-portable pattern.
    """
    assert portable_source(pattern) is None


def test_dollar_compiles_to_the_end_of_the_string() -> None:
    r"""Translate the ``$`` anchor to ``\Z`` and leave ``$`` inside a class or escaped alone."""
    assert portable_source(r"a$|[$]\$") == r"a\Z|[$]\$"


@pytest.mark.parametrize(
    ("pattern", "subject", "found"),
    [
        ("^user-[0-9]+$", "user-42\n", False),
        (r"^\d+$", "٣", False),
        (r"^\w+$", "é", False),
        (r"caf\b", "café", True),
        ("^a.b$", "a\nb", True),
    ],
)
def test_compiled_source_has_portable_semantics(pattern: str, subject: str, *, found: bool) -> None:
    """Search with the compiled source the way the ``matches`` operator does.

    Args:
        pattern: A portable pattern.
        subject: The attribute value.
        found: Whether the pattern should be found in the subject.
    """
    source = portable_source(pattern)
    assert source is not None
    assert (re.compile(source, re.ASCII | re.DOTALL).search(subject) is not None) is found

"""The portable regular expression dialect accepted by the ``matches`` operator."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Final

import pytest

from flagvane.evaluation import evaluate
from flagvane.evaluation.regex import MAX_PATTERN_LENGTH, portable_source

if TYPE_CHECKING:
    from flagvane.evaluation import JSONValue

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
    "(?:a|b)?",
    "(a+)?",
    "(a+){0,1}",
    "(a*){1}",
    "(ab){3}",
    "(?:ab)+",
    "(a)(b)",
    "(?=a)a",
    "(?!b)a",
    "a||b",
    "x$|y",
    "café",
    "\U0001f600+",
    "x" * MAX_PATTERN_LENGTH,
]

CATASTROPHIC: Final = [
    "^(a+)+$",
    "(a|a)*$",
    "(a*)*$",
    "(a{1000}){1000}",
    "(?:a|b)*",
    "(a+)*",
    "(a+){2}",
    "(a+){1,}",
    "(a?){2,3}",
    "((a+)?)+",
    "((a)+)+",
    "(?:(?:a|b)c)+",
    "(?=a)(a+)+",
    "(?:a[a-z]+)*",
    "(?:-+a)*",
    "(?:-+a+)*",
    "(?:-?a+)*",
    "(?:-a+b)*",
    "(?:-a+|b)*",
    "(?:-a+(?=b))*",
    "(?:-a*a*)*",
    "(?:(?:-a+)*)*",
    "(?:-(?:a|b)+)*",
    "x(?:-a*)*(?:-a*)*b",
]

ADJACENT: Final = [
    "ba*a*c",
    "x?a*a*a*b",
    r"x\w*\w*\w*[^\w!]",
    "ba*b?a*c",
    "(a*|b)a*c",
    "a{1,}a{2,}",
    "ba*aa*aa*aa*c",
    "a{0,99}a{0,99}a{0,99}$",
    "foo.*bar.*baz",
    ".*x.*x.*y",
    "^.*a.*b.*c.*d$",
    "a?" * 12 + "b",
    "(?:a|a)" * 12 + "b",
    "ba*" + "a" * 17 + "b",
    "(?=.*b)" * 9,
    "b.*ab" + "a{0,2}" * 6 + "b",
    "a?" * 11 + r"b\w+c",
    "(?:a(?=a))*",
    "xa*b*c*d*e*f*g*h*i*x",
    "^[a-z-]+(?:-[a-z]+)*$",
    "(?:a|a)(?:-a*)*b",
    "x?(?:-[a-z]*)+[a-z](?:-[a-z]*)*b",
    "[ab][a-z]*[a-z-]{15}(?:-a*)*c",
]

SAFE: Final = [
    ".*foo.*",
    "^.*foo.*$",
    "^.*foo",
    "foo.*$",
    "^.*@.*$",
    "^.+@.+$",
    ".+foo.+",
    ".*foo.*|.*bar.*",
    "^.*(foo|bar).*$",
    "^.*foo.*bar$",
    "^(.*foo.*)$",
    r"^[^@]+@[^@]+\.[^@]+$",
    r"[^@]+@[^@]+\.[^@]+",
    "^[a-z0-9]+[a-z0-9-]*$",
    r"^\d+\.?\d*$",
    r"\w*foo\w*",
    r"^(?=.*[a-z])(?=.*\d).*$",
    "a*a*$",
    "a|.*b.*$",
    "^.*?foo.*?$",
    ".*^foo",
    "^[a-z0-9]+(?:-[a-z0-9]+)*$",
    "^[a-z0-9]+(-[a-z0-9]+)*$",
    "[a-z0-9]+(?:-[a-z0-9]+)*",
    r"^\d+(?:\.\d+){1,3}$",
    "(?:-a*)*b",
    r"^[a-z]+(?:\.[a-z]+)*@[a-z]+(?:\.[a-z]+)+$",
]

SUBJECTS: Final = [
    "",
    "foo",
    "a foo b",
    "foo\nbar",
    "xfoo bar",
    "@",
    "a@b",
    "a@b.c",
    "a.b@c",
    "a.b@c.d.e",
    "a@@b.c",
    "12.5",
    "12.5.1",
    "ab-1",
    "-ab",
    "aaa",
    "ab-1-c",
    "ab--c",
    "ab-",
    "1.2.3.4.5",
]

BOUNDED: Final = [
    "a*b",
    "a*" + "a" * 8 + "b",
    "a*a{1,3}b",
    "a{0,10}a{0,10}b",
    "a?" * 8 + "b",
    "(?:a|aa)" * 8 + "b",
    "^" + "(?=.*b)" * 8,
    "(?=.*b)" * 2,
    "a{0,10}" * 3 + "b",
    r"a\w*\w{3}-",
    "a.*..b",
    "a" + "(?=.)" * 4 + ".*[^b]c",
]

OVER_BUDGET: Final = [
    "(?=.*b)" * 3,
    r"\d\w*\d{4}-",
    "a.*[^b]{2}c",
    "a" + "(?=.)" * 5 + ".*[^b]c",
    "[ab].*....c",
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
    "x" * (MAX_PATTERN_LENGTH + 1),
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


@pytest.mark.parametrize("pattern", CATASTROPHIC)
def test_rejects_patterns_that_backtrack_catastrophically(pattern: str) -> None:
    """Reject a repeating quantifier on a group that holds a quantifier or an alternation.

    Args:
        pattern: A pattern that a backtracking engine can run in exponential time.
    """
    assert portable_source(pattern) is None


@pytest.mark.parametrize("pattern", ADJACENT)
def test_rejects_patterns_with_too_many_overlapping_paths(pattern: str) -> None:
    """Reject quantifiers and alternatives that give a search too many paths over the same text.

    Args:
        pattern: A pattern that a backtracking engine can run in polynomial time.
    """
    assert portable_source(pattern) is None


@pytest.mark.parametrize("pattern", OVER_BUDGET)
def test_rejects_patterns_over_the_work_budget(pattern: str) -> None:
    """Reject a pattern whose parts each keep within their own limits, but not within the limit on their sum.

    Args:
        pattern: A pattern with more estimated work than the budget.
    """
    assert portable_source(pattern) is None


def test_a_part_repeated_zero_times_is_not_charged_as_an_atom() -> None:
    """Accept a pattern whose only costly part is never read."""
    assert portable_source(r"a.*..\d\db") is None
    assert portable_source(r"a.*.{0}.\d\db") is not None


@pytest.mark.parametrize("pattern", BOUNDED)
def test_accepted_overlapping_pattern_searches_1_kib_quickly(pattern: str) -> None:
    """Accept a pattern near the limits and fail to find it in 1 KiB in under 100 ms.

    Args:
        pattern: A pattern with some overlap between its parts.
    """
    source = portable_source(pattern)
    assert source is not None
    compiled = re.compile(source, re.ASCII | re.DOTALL)
    started = time.perf_counter()
    assert compiled.search("a" * 1024) is None
    assert time.perf_counter() - started < 0.1


@pytest.mark.parametrize("pattern", SAFE)
def test_common_safe_shapes_match_what_they_always_matched(pattern: str) -> None:
    """Accept a common shape, and find it in exactly the subjects the pattern as written is found in.

    Args:
        pattern: A pattern whose redundant ends are dropped, or that is anchored.
    """
    source = portable_source(pattern)
    assert source is not None
    written = re.compile(pattern.replace("$", r"\Z"), re.ASCII | re.DOTALL)
    compiled = re.compile(source, re.ASCII | re.DOTALL)
    for subject in SUBJECTS:
        assert (compiled.search(subject) is None) is (written.search(subject) is None), subject


@pytest.mark.parametrize("pattern", SAFE)
def test_common_safe_shapes_search_1_kib_quickly(pattern: str) -> None:
    """Search 1 KiB subjects aimed at backtracking with a common shape in under 100 ms each.

    Args:
        pattern: A pattern whose redundant ends are dropped, or that is anchored.
    """
    source = portable_source(pattern)
    assert source is not None
    compiled = re.compile(source, re.ASCII | re.DOTALL)
    for unit in ("a", "1", "@", ".", "fo", "foo", "a@", "a@a.", "foo\n", "-", "-a", "a-", "-aaaaaaa", "1."):
        subject = (unit * 1024)[:1023] + "!"
        started = time.perf_counter()
        compiled.search(subject)
        assert time.perf_counter() - started < 0.1, unit


def test_evaluating_a_polynomial_pattern_on_1_kib_is_refused_quickly() -> None:
    """Answer a flag error, without searching, for ``ba*a*a*c`` against 1 KiB in under 100 ms."""
    flag: JSONValue = {
        "key": "flag",
        "on": True,
        "salt": "salt",
        "variations": [False, True],
        "off_variation": 0,
        "fallthrough": {"variation": 0},
        "rules": [
            {
                "id": "rule",
                "clauses": [{"attribute": "attr", "op": "matches", "values": ["ba*a*a*c"]}],
                "variation": 1,
            }
        ],
    }
    started = time.perf_counter()
    result = evaluate(flag, {"kind": "user", "targetingKey": "user-1", "attributes": {"attr": "a" * 1024}}, {}, {})
    assert time.perf_counter() - started < 0.1
    assert (result.reason, result.error_code) == ("ERROR", "MALFORMED_FLAG")
    assert result.error_message == ('matches pattern "ba*a*a*c" is outside the portable dialect or too slow to search')


@pytest.mark.parametrize("pattern", ["^(a+)+$", "(a|a)*$", "(a*)*$", "^(a+)?(a+)?$", "^(?:ab)+$"])
def test_hostile_pattern_on_long_input_is_refused_or_fast(pattern: str) -> None:
    """Refuse a hostile pattern, or search a long adversarial input with it in under 100 ms.

    Args:
        pattern: A pattern aimed at backtracking.
    """
    source = portable_source(pattern)
    if source is None:
        return
    compiled = re.compile(source, re.ASCII | re.DOTALL)
    started = time.perf_counter()
    compiled.search("a" * 1024 + "b")
    assert time.perf_counter() - started < 0.1


def test_the_management_api_holds_the_same_rule() -> None:
    """The API's save-time copy of the pattern rule is byte for byte this SDK's."""
    root = Path(__file__).resolve().parents[3]
    copy = root / "backend" / "app" / "portable_regex.py"
    rule = root / "sdks" / "python" / "src" / "flagvane" / "evaluation" / "regex.py"
    assert copy.read_bytes() == rule.read_bytes(), f"copy {rule} over {copy}"

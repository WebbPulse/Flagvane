r"""The portable regular expression dialect of the ``matches`` operator.

A pattern is accepted only when an allowlist tokenizer can read every character of it. The subset is the one
that Python ``re`` (with ``re.ASCII | re.DOTALL``) and JavaScript ``RegExp`` (with the ``su`` flags) read
identically: ``$`` is the end of the string only, ``.`` matches any character, ``\d``, ``\w`` and ``\b`` are
ASCII-only, and named groups, inline flags, lookbehind, backreferences, ``\s`` and identity escapes of
non-syntax characters are outside it. The TypeScript SDK's ``regex.ts`` implements the same tokenizer.

``matches`` only asks whether a pattern is found, so ``*`` and ``+`` on the first or last atom of an alternative of
the whole pattern are redundant and are read as ``{0}`` and ``{1}``, and ``^`` before a leading ``.*`` or ``$``
after a trailing ``.*`` is dropped. ``^.*foo.*$`` therefore searches for ``foo``, and is accepted.

The dialect also refuses patterns that a backtracking engine can take too long to search with:

* A repeating quantifier (anything but ``?``, ``{0,1}`` or ``{1}``) on a group that already holds a quantifier,
  an alternation or a lookahead, such as ``(a+)+``, ``(a|a)*`` or ``(a{1000}){1000}``. The exception is a group
  of one atom and one quantified atom that share no character, such as ``(?:-[a-z0-9]+)*``: its first atom
  marks where every repeat starts, so text divides into repeats in one way only. It counts as
  ``DELIMITED_PATHS`` paths, and does not overlap a
  quantifier right before it that cannot match its first atom.
* Two long quantifiers (``*``, ``+``, ``{n,}`` or a bound above ``MAX_SHORT_REPEAT``) that can match a common
  character, when every atom between them can match a character both can, such as ``ba*a*c``, ``x.*x.*x`` or
  ``a{0,99}a{0,99}``. ``a*b*``, ``[a-z]+-[a-z]+`` and ``[a-z.]+@[a-z.]+`` are accepted. A pattern whose every
  alternative starts with ``^`` is tried from one place only, so it may hold two such quantifiers but not
  three: ``^[^@]+@[^@]+\.[^@]+$`` is accepted.
* Short quantifiers, optional atoms and overlapping alternatives that together give more than ``MAX_PATHS`` ways
  to reach one point of the pattern, such as ``a?`` twelve times or ``a?a?a?b\w+``, counting a long
  quantifier as ``LONG_PATHS``. An anchored pattern may have ``ANCHORED_PATHS``, but there short
  quantifiers multiply the paths of long ones.
* A long quantifier followed by more than ``MAX_ABSORBED`` atoms that can all match one of its characters.
  Short quantifiers and overlapping alternatives may be followed by more, the fewer paths they give, and an
  exact repeat such as ``a{3}`` counts as that many atoms.
* More than ``MAX_SCANS`` lookaheads that hold a quantifier.
* More than eight quantifiers whose end is still open at one point, such as ``a*b*c*d*e*f*g*h*i*``.
* More than ``MAX_WORK`` estimated work in total. Every atom, assertion, alternative and quantifier costs a weight
  times the ways to reach it, and the costs add up over the whole pattern, lookaheads included. Atoms that can match
  characters above U+FFFF, counted repeats and repeated groups weigh the most, so ``\d\w*\d{3}-`` is accepted and
  ``\d\w*\d{4}-`` is not. A long quantifier after more than ``_MAX_SIZE`` groups,
  classes and repeats weighs double. An anchored pattern may have ``LONG_PATHS`` times as much.

A pattern longer than ``MAX_PATTERN_LENGTH`` code points is refused too. These limits bound a search only on a
short attribute, so ``matches`` never matches one longer than ``MAX_SUBJECT_LENGTH`` code points.
"""

from __future__ import annotations

import re
from contextlib import suppress
from dataclasses import dataclass, field
from itertools import takewhile
from typing import TYPE_CHECKING, Final, Literal

if TYPE_CHECKING:
    from collections.abc import Iterable

SYNTAX_CHARACTERS: Final = frozenset("^$\\.*+?()[]{}|/")
MAX_REPEAT: Final = 1000
MAX_PATTERN_LENGTH: Final = 1024
MAX_SUBJECT_LENGTH: Final = 1024
MAX_SHORT_REPEAT: Final = 10
LONG_PATHS: Final = 1024
DELIMITED_PATHS: Final = 2 * LONG_PATHS
MAX_PATHS: Final = 3072
ANCHORED_PATHS: Final = LONG_PATHS * LONG_PATHS
MAX_ABSORBED: Final = 16
MAX_SCANS: Final = 8
MAX_WORK: Final = 56 * LONG_PATHS

_MAX_RUNS: Final = 8
_MAX_SEPARATORS: Final = 64
_DELIMITED_ATOMS: Final = 2
_LAST_NARROW: Final = 0xFFFF
_UNROLLED_REPEATS: Final = 3
_NARROW_ATOM: Final = 4
_WIDE_ATOM: Final = 14
_LONG_WEIGHTS: Final = (12, 19)
_LONG_COUNTED_WEIGHTS: Final = (23, 33)
_DELIMITED_WEIGHTS: Final = (17, 19)
_OPTIONAL_WEIGHTS: Final = (7, 17)
_UNROLLED_WEIGHTS: Final = (12, 27)
_SHORT_COUNTED_WEIGHTS: Final = (26, 52)
_BOUNDARY: Final = 10
_BRANCH: Final = 6
_EDGE: Final = 2
_LOOKAHEAD: Final = 15
_CAPTURE: Final = 15
_SKIPPED_ATOM: Final = 5
_SKIPPED_GROUP: Final = 14
_MAX_SIZE: Final = 24
_LOOKAHEAD_SIZE: Final = 2
_TOKEN_SIZES: Final[dict[str, int]] = {"(": 2, "|": 2} | dict.fromkeys("[\\.^$*+?{", 1)

_TOKEN: Final = re.compile(r"\\.|\[\^?(?:\\.|[^\]\\])*\]|.", re.DOTALL)
_REPEATS: Final = (["*"], ["+"])
_BOUNDARIES: Final = frozenset("bB")
_EDGES: Final = frozenset("^$")
_CONTROL_ESCAPES: Final[dict[str, str]] = {"n": "\n", "r": "\r", "t": "\t", "f": "\f", "v": "\v"}
_HEX_DIGITS: Final = frozenset("0123456789abcdefABCDEF")
_DECIMAL_DIGITS: Final = frozenset("0123456789")
_CLASS_DOUBLES: Final = frozenset("&~|-")
_SYMBOL_BOUNDS: Final[dict[str, tuple[int, int | None]]] = {"*": (0, None), "+": (1, None), "?": (0, 1)}
_LOOKAHEADS: Final = frozenset("=!")
_FIRST_SURROGATE: Final = 0xD800
_LAST_SURROGATE: Final = 0xDFFF
_HEX_BASE: Final = 16
_BYTE_ESCAPE_LENGTH: Final = 2
_UNIT_ESCAPE_LENGTH: Final = 4
_PYTHON_END: Final = "\\Z"
_LAST_CODE_POINT: Final = 0x10FFFF

_CharSet = tuple[tuple[int, int], ...]
"""The characters an atom can match, as sorted, disjoint, inclusive code point ranges."""

_ANYTHING: Final[_CharSet] = ((0, _LAST_CODE_POINT),)
_DIGITS: Final[_CharSet] = ((ord("0"), ord("9")),)
_WORD: Final[_CharSet] = (
    (ord("0"), ord("9")),
    (ord("A"), ord("Z")),
    (ord("_"), ord("_")),
    (ord("a"), ord("z")),
)


class _RejectedError(Exception):
    """Raised inside the tokenizer when the pattern leaves the portable subset."""


def _is_surrogate(code_point: int) -> bool:
    """Report whether a code point is a UTF-16 surrogate.

    Args:
        code_point: The code point.

    Returns:
        Whether it lies in U+D800 to U+DFFF.
    """
    return _FIRST_SURROGATE <= code_point <= _LAST_SURROGATE


def _single(code_point: int) -> _CharSet:
    """Build the set holding one character.

    Args:
        code_point: The character's code point.

    Returns:
        The set.
    """
    return ((code_point, code_point),)


def _union(ranges: Iterable[tuple[int, int]]) -> _CharSet:
    """Merge ranges in any order, overlapping or not, into one set.

    Args:
        ranges: Inclusive code point ranges.

    Returns:
        The set of every character in any range.
    """
    merged: list[tuple[int, int]] = []
    for low, high in sorted(ranges):
        if merged and low <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], high))
        else:
            merged.append((low, high))
    return tuple(merged)


def _complement(chars: _CharSet) -> _CharSet:
    """Build the set of every character outside a set.

    Args:
        chars: The set.

    Returns:
        Its complement.
    """
    gaps: list[tuple[int, int]] = []
    start = 0
    for low, high in chars:
        if start < low:
            gaps.append((start, low - 1))
        start = high + 1
    if start <= _LAST_CODE_POINT:
        gaps.append((start, _LAST_CODE_POINT))
    return tuple(gaps)


def _intersect(left: _CharSet, right: _CharSet) -> _CharSet:
    """Build the set of the characters two sets share.

    Args:
        left: One set.
        right: The other set.

    Returns:
        The characters in both, empty when there are none.
    """
    return tuple(
        (max(low, other_low), min(high, other_high))
        for low, high in left
        for other_low, other_high in right
        if low <= other_high and other_low <= high
    )


_SHORTHANDS: Final[dict[str, _CharSet]] = {
    "d": _DIGITS,
    "D": _complement(_DIGITS),
    "w": _WORD,
    "W": _complement(_WORD),
}


_GroupKind = Literal["plain", "capture", "lookahead"]
"""The kind of a group, where no quantifier may follow a lookahead."""

_GROUP_WEIGHTS: Final[dict[_GroupKind, int]] = {"plain": _BRANCH, "capture": _CAPTURE, "lookahead": _LOOKAHEAD}


def _is_wide(chars: _CharSet) -> bool:
    """Report whether a set holds a character that UTF-16 stores as two units.

    Args:
        chars: The set.

    Returns:
        Whether any character in it is above U+FFFF.
    """
    return any(high > _LAST_NARROW for _, high in chars)


def _repeat_weight(chars: _CharSet, low: int, high: int | None, group: _GroupKind | None) -> int:
    """Weigh one repeat of a quantified atom.

    Args:
        chars: The characters the atom can match.
        low: The fewest repeats.
        high: The most repeats, or ``None`` when there is no limit.
        group: The kind of group the atom is, or ``None`` when it is not a group.

    Returns:
        The weight, higher when an engine has to count the repeats or to restore a group.
    """
    repeats = low if high is None else high
    if high is None or high > MAX_SHORT_REPEAT:
        weights = _LONG_WEIGHTS if repeats <= _UNROLLED_REPEATS else _LONG_COUNTED_WEIGHTS
    elif repeats <= 1:
        weights = _OPTIONAL_WEIGHTS
    else:
        weights = _UNROLLED_WEIGHTS if repeats <= _UNROLLED_REPEATS else _SHORT_COUNTED_WEIGHTS
    wide = _is_wide(chars)
    if group is None:
        return 0 if low == high == 1 else weights[wide]
    return max(weights[wide], _LONG_COUNTED_WEIGHTS[wide]) + (_CAPTURE if group == "capture" else 0)


@dataclass(frozen=True)
class _Run:
    """A quantifier that may have ended anywhere up to the current position.

    Attributes:
        chars: The characters its atom can match.
        paths: How many ways a search can leave it from one starting point.
        separators: The first atoms read since, each narrowed to ``chars``.
        absorbed: How many atoms were read since.
    """

    chars: _CharSet
    paths: int
    separators: tuple[_CharSet, ...] = ()
    absorbed: int = 0

    def rereads(self, atom: _CharSet) -> bool:
        """Report whether one more atom can add a step for every way to leave the quantifier.

        Atoms that share no character match any one position of the text at most once between them, so only the first
        two of them add steps.

        Args:
            atom: The characters the atom can match.

        Returns:
            Whether it can.
        """
        if len(self.separators) < _DELIMITED_ATOMS or self.absorbed > len(self.separators):
            return True
        shared = _intersect(self.chars, atom)
        return any(_intersect(separator, shared) for separator in self.separators)

    def absorb(self, atom: _CharSet, budget: int) -> _Run | None:
        """Read one more atom after the quantifier.

        Args:
            atom: The characters the atom can match.
            budget: The most paths times atoms read since that the pattern may have.

        Returns:
            The run past the atom, or ``None`` when the atom fixes where the quantifier ended.

        Raises:
            _RejectedError: Too many atoms can match one of the quantifier's characters.
        """
        shared = _intersect(self.chars, atom)
        if not shared:
            return None
        absorbed = self.absorbed + 1
        if self.paths * absorbed > budget:
            alike = sum(1 for separator in self.separators if _intersect(separator, shared))
            if self.paths * (alike + absorbed - len(self.separators)) > budget:
                raise _RejectedError
        separators = self.separators
        if len(separators) < _MAX_SEPARATORS:
            separators = (*separators, shared)
        return _Run(self.chars, self.paths, separators, absorbed)

    def links(self, atom: _CharSet) -> bool:
        """Report whether a repeat of an atom can match what this quantifier and the atoms since could.

        Args:
            atom: The characters the repeated atom can match.

        Returns:
            Whether text can move between the two quantifiers.
        """
        shared = _intersect(self.chars, atom)
        return bool(shared) and all(_intersect(separator, shared) for separator in self.separators)

    def ends_at(self, delimiter: _CharSet) -> bool:
        """Report whether a delimiter can only match right where this quantifier stops.

        Args:
            delimiter: The characters that start every repeat of the group that comes next.

        Returns:
            Whether the group follows the quantifier directly and the quantifier cannot match its delimiter.
        """
        return self.absorbed == 0 and not _intersect(self.chars, delimiter)


def _merge(runs: Iterable[_Run]) -> list[_Run]:
    """Combine the runs that match the same characters, keeping the worst case of each.

    Args:
        runs: The runs.

    Returns:
        One run for each set of characters.

    Raises:
        _RejectedError: More runs are left than the analysis follows.
    """
    kept: dict[_CharSet, _Run] = {}
    for run in runs:
        other = kept.get(run.chars, run)
        shared = takewhile(lambda pair: pair[0] == pair[1], zip(other.separators, run.separators, strict=False))
        kept[run.chars] = _Run(
            run.chars,
            max(other.paths, run.paths),
            tuple(separator for separator, _ in shared),
            max(other.absorbed, run.absorbed),
        )
    if len(kept) > _MAX_RUNS:
        raise _RejectedError
    return list(kept.values())


def _compatible(left: list[_CharSet], right: list[_CharSet]) -> bool:
    """Report whether two alternatives can match at the same place, judged by their first atoms.

    Args:
        left: The first atoms of one alternative.
        right: The first atoms of the other.

    Returns:
        Whether no position tells them apart.
    """
    return all(_intersect(one, other) for one, other in zip(left, right, strict=False))


@dataclass
class _Group:
    """An open group while the tokenizer reads its contents.

    Attributes:
        kind: The kind of group, where no quantifier may follow a lookahead.
        complex: Whether the group holds a quantifier, an alternation or a lookahead, so repeating it can
            backtrack exponentially.
        entry: The live runs where the group opened.
        exits: The live runs at the end of each alternative read so far.
        consumed: The characters the group's atoms can match.
        leads: The first atoms of each alternative.
        leading: Whether the next atom belongs to the current alternative's first atoms.
        atoms: The characters of each atom read so far, a nested group counting as one.
        delimited: Whether the group so far is one atom, then one quantified atom that shares no character with it.
        work: The work of the pattern up to where the group opened.
        size: The size of the pattern up to where the group opened.
    """

    kind: _GroupKind
    entry: list[_Run]
    work: int = 0
    size: int = 0
    complex: bool = False
    exits: list[_Run] = field(default_factory=list[_Run])
    consumed: list[tuple[int, int]] = field(default_factory=list[tuple[int, int]])
    leads: list[list[_CharSet]] = field(default_factory=lambda: [[]])
    leading: bool = True
    atoms: list[_CharSet] = field(default_factory=list[_CharSet])
    delimited: bool = False

    def read_atom(self, chars: _CharSet) -> None:
        """Record an atom or a nested group.

        Args:
            chars: The characters it can match.
        """
        self.consumed.extend(chars)
        self.atoms.append(chars)
        self.delimited = False

    def read_quantifier(self) -> None:
        """Record a quantifier on the last atom."""
        self.delimited = not self.complex and len(self.atoms) == _DELIMITED_ATOMS and not _intersect(*self.atoms)
        self.complex = True

    def alternatives(self) -> int:
        """Count the alternatives that can match at the same place.

        Returns:
            The most alternatives that no early atom tells apart, at least one.
        """
        return max(
            1 + sum(1 for other in self.leads[:index] if _compatible(lead, other))
            for index, lead in enumerate(self.leads)
        )


class _Tokenizer:
    """Reads a pattern token by token and emits the equivalent Python ``re`` source.

    ``_runs`` holds the quantifiers whose end is still ambiguous at the current position, and ``_before_atom`` is
    its value before the last atom. ``_ambiguity`` is how many ways linked quantifiers can divide the text
    read so far, which multiplies the cost of whatever follows. ``_work`` estimates the steps of a whole search, and
    ``_atom_group`` is the kind of group the last atom is, or ``None``, and ``_group_work`` the work inside that group.
    ``_work_before_atom`` is the work without the last atom, for a repeat of zero. ``_size`` counts the parts read so
    far other than plain characters, with an exact or bounded repeat counting up to ``_UNROLLED_REPEATS`` times, and
    ``_atom_size`` is the last atom's share. The first of ``_groups`` stands
    for the whole pattern.
    """

    def __init__(self, pattern: str, *, anchored: bool) -> None:
        """Start reading a pattern.

        Args:
            pattern: The pattern, with its redundant ends dropped.
            anchored: Whether to judge the pattern as one tried from a single place.
        """
        self._pattern = pattern
        self._anchored = anchored
        self._tail = 0
        self._max_paths = ANCHORED_PATHS if anchored else MAX_PATHS
        self._max_absorbed = MAX_ABSORBED * (ANCHORED_PATHS if anchored else LONG_PATHS)
        self._position = 0
        self._output: list[str] = []
        self._groups: list[_Group] = [_Group("plain", entry=[])]
        self._complex_atom = False
        self._delimiter: _CharSet | None = None
        self._runs: list[_Run] = []
        self._before_atom: list[_Run] = []
        self._atom: _CharSet = ()
        self._alternatives = 1
        self._most_paths = 1
        self._ambiguity = 1
        self._scans = 0
        self._work = 0
        self._group_work = 0
        self._atom_group: _GroupKind | None = None
        self._work_before_atom = 0
        self._size = 0
        self._atom_size = 0
        self._max_work = MAX_WORK * (LONG_PATHS if anchored else 1)

    def _spend(self, weight: int, paths: int) -> None:
        """Add the cost of one part of the pattern to the work of a search.

        A long quantifier has fewer ways to end the further along the text a search starts, half of them on average,
        so ways that come from short quantifiers alone count double.

        Args:
            weight: The cost of reaching the part once.
            paths: The ways to reach it, not counting overlapping alternatives.

        Raises:
            _RejectedError: A search could take too much work.
        """
        ways = paths * self._alternatives
        self._work += weight * (ways if ways >= LONG_PATHS else 2 * ways)
        if self._work > self._max_work:
            raise _RejectedError

    def _reach(self) -> int:
        """Count the ways a search can reach the current position from one starting point.

        Returns:
            The ways, not counting overlapping alternatives.
        """
        return max([self._ambiguity, *(run.paths for run in self._runs)])

    def _peek(self, offset: int = 0) -> str | None:
        """Look ahead without consuming.

        Args:
            offset: How many characters past the current one to look.

        Returns:
            The character, or ``None`` past the end of the pattern.
        """
        index = self._position + offset
        return self._pattern[index] if index < len(self._pattern) else None

    def _take(self) -> str:
        """Consume one character.

        Returns:
            The character.

        Raises:
            _RejectedError: The pattern ended early.
        """
        char = self._peek()
        if char is None:
            raise _RejectedError
        self._position += 1
        return char

    def _hex(self, length: int) -> int:
        """Consume a fixed number of hexadecimal digits.

        Args:
            length: The number of digits.

        Returns:
            Their value.

        Raises:
            _RejectedError: A digit is missing or not hexadecimal.
        """
        digits = "".join(self._take() for _ in range(length))
        if not all(digit in _HEX_DIGITS for digit in digits):
            raise _RejectedError
        return int(digits, _HEX_BASE)

    def _character_escape(self, letter: str) -> int | None:
        """Read an escape that stands for one character, after its backslash and letter.

        Args:
            letter: The character after the backslash.

        Returns:
            The code point it stands for, or ``None`` when ``letter`` starts no character escape.

        Raises:
            _RejectedError: A hexadecimal escape is malformed or names a surrogate.
        """
        if letter in _CONTROL_ESCAPES:
            return ord(_CONTROL_ESCAPES[letter])
        if letter == "x":
            return self._hex(_BYTE_ESCAPE_LENGTH)
        if letter == "u":
            code_point = self._hex(_UNIT_ESCAPE_LENGTH)
            if _is_surrogate(code_point):
                raise _RejectedError
            return code_point
        if letter in SYNTAX_CHARACTERS:
            return ord(letter)
        return None

    def _escape(self) -> bool:
        """Read an escape outside a character class, after its backslash.

        Returns:
            Whether a quantifier may follow it.

        Raises:
            _RejectedError: The escape is outside the subset.
        """
        letter = self._take()
        if letter in _SHORTHANDS:
            self._consume(_SHORTHANDS[letter])
            return True
        if letter in _BOUNDARIES:
            self._spend(_BOUNDARY, self._reach())
            return False
        code_point = self._character_escape(letter)
        if code_point is None:
            raise _RejectedError
        self._consume(_single(code_point))
        return True

    def _class_atom(self) -> int | _CharSet:
        r"""Read one member of a character class.

        Returns:
            The code point of a single character, or the characters of a shorthand such as ``\d``.

        Raises:
            _RejectedError: The member is outside the subset.
        """
        char = self._take()
        if char == "\\":
            letter = self._take()
            if letter in _SHORTHANDS:
                return _SHORTHANDS[letter]
            if letter == "-":
                return ord(letter)
            code_point = self._character_escape(letter)
            if code_point is None:
                raise _RejectedError
            return code_point
        if char == "[" or (char in _CLASS_DOUBLES and self._peek() == char):
            raise _RejectedError
        return ord(char)

    def _character_class(self) -> None:
        """Read a character class, after its opening bracket.

        Raises:
            _RejectedError: The class is empty, unterminated or holds a construct outside the subset.
        """
        negated = self._peek() == "^"
        if negated:
            self._take()
        if self._peek() == "]":
            raise _RejectedError
        members: list[tuple[int, int]] = []
        first = True
        while self._peek() != "]":
            dash = self._peek() == "-"
            low = self._class_atom()
            if dash and not first and self._peek() != "]":
                raise _RejectedError
            first = False
            if self._peek() == "-" and self._peek(1) not in {"]", None}:
                self._take()
                high = self._class_atom()
                if not isinstance(low, int) or not isinstance(high, int) or low > high:
                    raise _RejectedError
                if self._peek() == "-" and self._peek(1) != "]":
                    raise _RejectedError
                members.append((low, high))
            else:
                members.extend(_single(low) if isinstance(low, int) else low)
        self._take()
        chars = _union(members)
        self._consume(_complement(chars) if negated else chars)

    def _group_opening(self) -> _GroupKind:
        """Read what follows an opening parenthesis.

        Returns:
            The kind of group, where no quantifier may follow a lookahead.

        Raises:
            _RejectedError: The group is a named group, lookbehind, inline flag or other extension.
        """
        if self._peek() != "?":
            return "capture"
        self._take()
        kind = self._take()
        if kind == ":":
            return "plain"
        if kind in _LOOKAHEADS:
            return "lookahead"
        raise _RejectedError

    def _consume(self, chars: _CharSet) -> None:
        """Record an atom that matches one character.

        Args:
            chars: The characters the atom can match.

        Raises:
            _RejectedError: Too many atoms follow overlapping alternatives, or can match a character of an earlier
                long quantifier, or a search could take too much work.
        """
        self._work_before_atom = self._work
        paths = max([self._ambiguity, *(run.paths for run in self._runs if run.rereads(chars))])
        self._spend(_WIDE_ATOM if _is_wide(chars) else _NARROW_ATOM, paths)
        self._group_work = 0
        self._atom_size = 1
        self._atom_group = None
        self._before_atom = self._runs
        self._atom = chars
        self._runs = self._absorb(self._runs)
        group = self._groups[-1]
        group.read_atom(chars)
        if group.leading:
            group.leads[-1].append(chars)

    def _absorb(self, runs: list[_Run]) -> list[_Run]:
        """Read the last atom once more after some runs and after the overlapping alternatives so far.

        Args:
            runs: The runs.

        Returns:
            The runs the atom leaves open.

        Raises:
            _RejectedError: Too many atoms follow overlapping alternatives, or can match a character of an earlier
                quantifier.
        """
        self._tail += self._alternatives > 1
        if self._alternatives * self._tail > self._max_absorbed:
            raise _RejectedError
        budget = self._max_absorbed // self._alternatives
        return [run for run in (run.absorb(self._atom, budget) for run in runs) if run is not None]

    def _next_alternative(self) -> None:
        """Start another alternative of the innermost open group, or of the whole pattern.

        Raises:
            _RejectedError: A search could take too much work.
        """
        group = self._groups[-1]
        group.exits.extend(self._runs)
        group.leads.append([])
        group.leading = True
        self._runs = group.entry
        self._spend(_BRANCH, self._reach())

    def _count_alternatives(self, group: _Group) -> None:
        """Multiply the paths through the pattern by those a finished group adds.

        Args:
            group: The group, or the whole pattern.

        Raises:
            _RejectedError: A search could take too many paths through the pattern.
        """
        self._alternatives *= group.alternatives()
        if self._alternatives * self._most_paths > self._max_paths:
            raise _RejectedError

    def _repeat_atom(self, low: int, high: int | None, delimiter: _CharSet | None = None) -> None:
        """Apply a quantifier to the last atom.

        Args:
            low: The fewest repeats.
            high: The most repeats, or ``None`` when there is no limit.
            delimiter: The characters that start every repeat, when the atom is a delimited group.

        Raises:
            _RejectedError: A search could take too many paths through the quantifier, or too much work.
        """
        own = LONG_PATHS if high is None or high > MAX_SHORT_REPEAT else high - low + 1
        if delimiter is not None:
            own = DELIMITED_PATHS
        linked = 1
        apart = 1
        for run in self._before_atom:
            if run.links(self._atom) and (delimiter is None or not run.ends_at(delimiter)):
                linked = max(linked, run.paths)
            else:
                apart = max(apart, run.paths)
        crossing = linked * self._ambiguity if self._anchored else max(linked, self._ambiguity)
        paths = own * crossing
        self._ambiguity *= min(own, linked)
        self._most_paths = max(self._most_paths, paths, apart * self._ambiguity)
        if self._most_paths > self._max_paths:
            raise _RejectedError
        short = high if high is not None and high <= MAX_SHORT_REPEAT else 1
        if high == 0:
            self._work = self._work_before_atom
        self._size += self._atom_size * max(min(high or low, _UNROLLED_REPEATS) - 1, 0)
        weight = self._weigh_repeat(low, high, delimited=delimiter is not None)
        self._spend(weight, max(paths, short * crossing, apart))
        self._spend(max(short - 1, 0), self._group_work)
        runs = self._runs
        for _ in range(1, short):
            runs = self._absorb(runs)
        runs = list(runs)
        if low == 0:
            runs.extend(self._before_atom)
        if low != high:
            runs.append(_Run(self._atom, paths))
        self._runs = _merge(runs)
        group = self._groups[-1]
        if group.leading and low == 0:
            group.leads[-1].pop()
        group.leading = False

    def _weigh_repeat(self, low: int, high: int | None, *, delimited: bool) -> int:
        """Weigh one repeat of the last atom.

        Some engines run a long quantifier at half speed when many parts come before it.

        Args:
            low: The fewest repeats.
            high: The most repeats, or ``None`` when there is no limit.
            delimited: Whether the atom is a delimited group.

        Returns:
            The weight.
        """
        if high == 0:
            return _SKIPPED_ATOM if self._atom_group is None else _SKIPPED_GROUP
        if delimited:
            weight = _DELIMITED_WEIGHTS[_is_wide(self._atom)]
        else:
            weight = _repeat_weight(self._atom, low, high, self._atom_group)
        is_long = high is None or high > MAX_SHORT_REPEAT
        return 2 * weight if is_long and self._size > _MAX_SIZE else weight

    def _mark_complex(self) -> None:
        """Record that the innermost open group holds an alternation, a lookahead or a complex group."""
        self._groups[-1].complex = True
        self._groups[-1].delimited = False

    def _repeat_bound(self) -> int:
        """Consume the decimal digits of a brace quantifier.

        Returns:
            Their value.

        Raises:
            _RejectedError: There are no digits or the value exceeds ``MAX_REPEAT``.
        """
        start = self._position
        while self._peek() in _DECIMAL_DIGITS:
            self._take()
        digits = self._pattern[start : self._position]
        if not digits or int(digits) > MAX_REPEAT:
            raise _RejectedError
        return int(digits)

    def _braces(self) -> tuple[int, int | None]:
        """Read a ``{n}``, ``{n,}`` or ``{n,m}`` quantifier, after its opening brace.

        Returns:
            The lower bound, and the upper bound or ``None`` when the quantifier has none.

        Raises:
            _RejectedError: The quantifier is malformed, out of range or has its bounds reversed.
        """
        low = self._repeat_bound()
        high: int | None = low
        if self._peek() == ",":
            self._take()
            high = None
            if self._peek() != "}":
                high = self._repeat_bound()
                if high < low:
                    raise _RejectedError
        if self._take() != "}":
            raise _RejectedError
        return low, high

    def _quantifier(self, char: str) -> None:
        """Read the rest of a quantifier and its optional lazy marker.

        Args:
            char: The quantifier's first character.

        Raises:
            _RejectedError: A brace quantifier is malformed, the quantifier repeats a group that holds a
                quantifier, an alternation or a lookahead and is not delimited, or a search could take too many
                paths through it.
        """
        low, high = self._braces() if char == "{" else _SYMBOL_BOUNDS[char]
        if self._complex_atom and (high is None or high > 1):
            if self._delimiter is None:
                raise _RejectedError
            self._repeat_atom(low, None, self._delimiter)
        else:
            self._repeat_atom(low, high)
        if self._peek() == "?":
            self._take()
        self._groups[-1].read_quantifier()

    def _close_group(self) -> bool:
        """Close the innermost group, after its closing parenthesis.

        Returns:
            Whether a quantifier may follow the group.

        Raises:
            _RejectedError: No group is open, or a search could take too many paths through this one.
        """
        if len(self._groups) == 1:
            raise _RejectedError
        group = self._groups.pop()
        self._count_alternatives(group)
        if group.complex or group.kind == "lookahead":
            self._mark_complex()
        self._complex_atom = group.complex
        self._delimiter = group.atoms[0] if group.delimited else None
        self._before_atom = group.entry
        self._group_work = (self._work - group.work) // self._alternatives
        self._work_before_atom = group.work
        self._atom_size = self._size - group.size
        self._atom_group = group.kind
        if group.kind == "lookahead":
            self._runs = group.entry
            self._scans += group.complex
            if self._scans > MAX_SCANS:
                raise _RejectedError
            return False
        self._runs = _merge([*group.exits, *self._runs])
        self._atom = _union(group.consumed)
        self._groups[-1].read_atom(self._atom)
        return True

    def _token(self, char: str, *, quantifiable: bool) -> bool:
        """Read one token outside a character class, after its first character.

        Args:
            char: The token's first character.
            quantifiable: Whether a quantifier may follow the previous token.

        Returns:
            Whether a quantifier may follow this token.

        Raises:
            _RejectedError: The token is outside the subset.
        """
        self._size += _TOKEN_SIZES.get(char, 0)
        if char == ")":
            return self._close_group()
        if char in _SYMBOL_BOUNDS or char == "{":
            if not quantifiable:
                raise _RejectedError
            self._quantifier(char)
            self._complex_atom = False
            return False
        self._complex_atom = False
        if char == "\\":
            return self._escape()
        if char == "[":
            self._character_class()
            return True
        if char == "(":
            kind = self._group_opening()
            self._size += _LOOKAHEAD_SIZE if kind == "lookahead" else 0
            self._groups[-1].leading = False
            work = self._work
            size = self._size - _TOKEN_SIZES[char]
            self._spend(_GROUP_WEIGHTS[kind], self._reach())
            self._groups.append(_Group(kind, entry=self._runs, work=work, size=size))
            return False
        if char in {"]", "}"}:
            raise _RejectedError
        if char == "|":
            self._mark_complex()
            self._next_alternative()
        elif char in _EDGES:
            self._spend(_EDGE, self._reach())
        else:
            self._consume(_ANYTHING if char == "." else _single(ord(char)))
        return char not in {"|", "^", "$"}

    def run(self) -> str:
        """Read the whole pattern.

        Returns:
            The Python ``re`` source with the same meaning.

        Raises:
            _RejectedError: The pattern is outside the subset.
        """
        quantifiable = False
        while self._peek() is not None:
            start = self._position
            char = self._take()
            quantifiable = self._token(char, quantifiable=quantifiable)
            self._output.append(_PYTHON_END if char == "$" else self._pattern[start : self._position])
        if len(self._groups) > 1:
            raise _RejectedError
        self._count_alternatives(self._groups[0])
        return "".join(self._output)


def _limit(tokens: list[str], index: int) -> bool:
    """Rewrite a ``*`` or ``+`` to the fewest repeats it allows, in place.

    The atom stays, so the tokenizer still reads it and still refuses whatever it would have refused.

    Args:
        tokens: The tokens of an alternative.
        index: The quantifier's index.

    Returns:
        Whether what lies beyond the atom is now at the end of the alternative too.
    """
    optional = tokens[index] == "*"
    tokens[index] = "{0}" if optional else "{1}"
    return optional


def _trim(tokens: list[str]) -> None:
    """Drop what is redundant at the ends of one alternative of the whole pattern, in place.

    Args:
        tokens: The alternative's tokens.
    """
    if tokens[:2] == ["^", "."] and tokens[2:3] in _REPEATS:
        del tokens[0]
    if tokens[-1:] == ["$"]:
        repeat = -3 if tokens[-2:-1] == ["?"] else -2
        if tokens[repeat - 1 : repeat] == ["."] and tokens[repeat : repeat + 1] in _REPEATS:
            tokens.pop()
    index = 1
    while tokens[index : index + 1] in _REPEATS and tokens[index - 1] != "^" and _limit(tokens, index):
        index += 3 if tokens[index + 1 : index + 2] == ["?"] else 2
    index = len(tokens) - (2 if tokens[-1:] == ["?"] else 1)
    while index > 0 and tokens[index : index + 1] in _REPEATS and tokens[index - 1] != ")" and _limit(tokens, index):
        index -= 3 if tokens[index - 2 : index - 1] == ["?"] else 2


def _simplify(pattern: str) -> tuple[str, bool]:
    """Drop the redundant ends of a pattern, which leaves whether it is found anywhere unchanged.

    Args:
        pattern: The pattern as written in the flag.

    Returns:
        The simplified pattern, and whether every alternative of it starts with ``^``.
    """
    alternatives: list[list[str]] = [[]]
    depth = 0
    for piece in _TOKEN.findall(pattern):
        depth += (piece == "(") - (piece == ")")
        if piece == "|" and depth == 0:
            alternatives.append([])
        else:
            alternatives[-1].append(piece)
    for tokens in alternatives:
        _trim(tokens)
    return "|".join("".join(tokens) for tokens in alternatives), all(tokens[:1] == ["^"] for tokens in alternatives)


def portable_source(pattern: str) -> str | None:
    """Check a ``matches`` pattern against the portable dialect.

    Args:
        pattern: The pattern as written in the flag.

    Returns:
        Source for Python ``re`` that is found in the same strings, to compile with ``re.ASCII | re.DOTALL``,
        or ``None`` when the pattern is outside the portable dialect.
    """
    if len(pattern) > MAX_PATTERN_LENGTH or any(_is_surrogate(ord(char)) for char in pattern):
        return None
    simplified, anchored = _simplify(pattern)
    for as_anchored in (False, True)[: 1 + anchored]:
        with suppress(_RejectedError):
            return _Tokenizer(simplified, anchored=as_anchored).run()
    return None

r"""The portable regular expression dialect of the ``matches`` operator.

A pattern is accepted only when an allowlist tokenizer can read every character of it. The subset is the one
that Python ``re`` (with ``re.ASCII | re.DOTALL``) and JavaScript ``RegExp`` (with the ``su`` flags) read
identically: ``$`` is the end of the string only, ``.`` matches any character, ``\d``, ``\w`` and ``\b`` are
ASCII-only, and named groups, inline flags, lookbehind, backreferences, ``\s`` and identity escapes of
non-syntax characters are outside it. The TypeScript SDK's ``regex.ts`` implements the same tokenizer.

The dialect also refuses the shapes that make a backtracking engine run in exponential time: a repeating
quantifier (anything but ``?``, ``{0,1}`` or ``{1}``) on a group that already holds a quantifier or an
alternation, such as ``(a+)+``, ``(a|a)*`` or ``(a{1000}){1000}``. With no repeat nested in another, the
product of nested repeat bounds never exceeds ``MAX_REPEAT``. A pattern longer than ``MAX_PATTERN_LENGTH``
code points is refused too.

Adjacent unbounded quantifiers (``*``, ``+`` or ``{n,}``) whose atoms can match a common character, such as
``a*a*`` or ``\w*[a-z]+``, are refused because they backtrack in polynomial time. Two quantifiers are adjacent
when everything between them can match the empty string, so ``a*b?a*``, ``a*\Ba*`` and ``(a*|b)a*`` are refused
and ``a*b*``, ``[a-z]+-[a-z]+`` and ``.*foo.*`` are not.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Iterable

SYNTAX_CHARACTERS: Final = frozenset("^$\\.*+?()[]{}|/")
MAX_REPEAT: Final = 1000
MAX_PATTERN_LENGTH: Final = 1024

_BOUNDARIES: Final = frozenset("bB")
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

_NOTHING: Final[_CharSet] = ()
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


def _overlap(left: _CharSet, right: _CharSet) -> bool:
    """Report whether two sets share a character.

    Args:
        left: One set.
        right: The other set.

    Returns:
        Whether any character is in both.
    """
    return any(low <= other_high and other_low <= high for low, high in left for other_low, other_high in right)


_SHORTHANDS: Final[dict[str, _CharSet]] = {
    "d": _DIGITS,
    "D": _complement(_DIGITS),
    "w": _WORD,
    "W": _complement(_WORD),
}


@dataclass
class _Group:
    """An open group while the tokenizer reads its contents.

    Attributes:
        lookahead: Whether the group is a lookahead, which no quantifier may follow.
        complex: Whether the group holds a quantifier or an alternation, so repeating it can backtrack
            exponentially.
        entry: The adjacent repeated characters where the group opened.
        exits: The adjacent repeated characters at the end of each alternative read so far.
        consumed: The characters the group's atoms can match.
    """

    lookahead: bool
    entry: _CharSet
    complex: bool = False
    exits: list[tuple[int, int]] = field(default_factory=list[tuple[int, int]])
    consumed: list[tuple[int, int]] = field(default_factory=list[tuple[int, int]])


class _Tokenizer:
    """Reads a pattern token by token and emits the equivalent Python ``re`` source.

    ``_adjacent`` holds the characters matched by every unbounded quantifier that can end at the current
    position, with nothing but empty matches after it. ``_before_atom`` is its value before the last atom.
    """

    def __init__(self, pattern: str) -> None:
        """Start reading a pattern.

        Args:
            pattern: The pattern as written in the flag.
        """
        self._pattern = pattern
        self._position = 0
        self._output: list[str] = []
        self._groups: list[_Group] = []
        self._complex_atom = False
        self._adjacent: _CharSet = _NOTHING
        self._before_atom: _CharSet = _NOTHING
        self._atom: _CharSet = _NOTHING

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

    def _group_opening(self) -> bool:
        """Read what follows an opening parenthesis.

        Returns:
            Whether the group is a lookahead, which no quantifier may follow.

        Raises:
            _RejectedError: The group is a named group, lookbehind, inline flag or other extension.
        """
        if self._peek() != "?":
            return False
        self._take()
        kind = self._take()
        if kind == ":":
            return False
        if kind in _LOOKAHEADS:
            return True
        raise _RejectedError

    def _consume(self, chars: _CharSet) -> None:
        """Record an atom that matches one character, which ends any run of adjacent quantifiers.

        Args:
            chars: The characters the atom can match.
        """
        self._before_atom = self._adjacent
        self._adjacent = _NOTHING
        self._atom = chars
        if self._groups:
            self._groups[-1].consumed.extend(chars)

    def _next_alternative(self) -> None:
        """Start another alternative of the innermost open group, or of the whole pattern."""
        if not self._groups:
            self._adjacent = _NOTHING
            return
        group = self._groups[-1]
        group.exits.extend(self._adjacent)
        self._adjacent = group.entry

    def _repeat_atom(self, low: int, high: int | None) -> None:
        """Apply a quantifier to the last atom.

        Args:
            low: The fewest repeats.
            high: The most repeats, or ``None`` when there is no limit.

        Raises:
            _RejectedError: The quantifier has no limit and follows an adjacent one that can match a common
                character.
        """
        adjacent = list(self._adjacent)
        if low == 0:
            adjacent.extend(self._before_atom)
        if high is None:
            if _overlap(self._before_atom, self._atom):
                raise _RejectedError
            adjacent.extend(self._atom)
        self._adjacent = _union(adjacent)

    def _mark_complex(self) -> None:
        """Record that the innermost open group holds a quantifier or an alternation."""
        if self._groups:
            self._groups[-1].complex = True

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
                quantifier or an alternation, or it has no limit and follows an adjacent one that can match a
                common character.
        """
        low, high = self._braces() if char == "{" else _SYMBOL_BOUNDS[char]
        if self._complex_atom and (high is None or high > 1):
            raise _RejectedError
        self._repeat_atom(low, high)
        if self._peek() == "?":
            self._take()
        self._mark_complex()

    def _close_group(self) -> bool:
        """Close the innermost group, after its closing parenthesis.

        Returns:
            Whether a quantifier may follow the group.

        Raises:
            _RejectedError: No group is open.
        """
        if not self._groups:
            raise _RejectedError
        group = self._groups.pop()
        if group.complex:
            self._mark_complex()
        self._complex_atom = group.complex
        self._before_atom = group.entry
        if group.lookahead:
            self._adjacent = group.entry
            return False
        self._adjacent = _union([*group.exits, *self._adjacent])
        self._atom = _union(group.consumed)
        if self._groups:
            self._groups[-1].consumed.extend(self._atom)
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
            self._groups.append(_Group(lookahead=self._group_opening(), entry=self._adjacent))
            return False
        if char in {"]", "}"}:
            raise _RejectedError
        if char == "|":
            self._mark_complex()
            self._next_alternative()
        matches_character = char not in {"|", "^", "$"}
        if matches_character:
            self._consume(_ANYTHING if char == "." else _single(ord(char)))
        return matches_character

    def run(self) -> str:
        """Read the whole pattern.

        Returns:
            The Python ``re`` source with the same meaning.

        Raises:
            _RejectedError: The pattern is outside the subset.
        """
        if len(self._pattern) > MAX_PATTERN_LENGTH or any(_is_surrogate(ord(char)) for char in self._pattern):
            raise _RejectedError
        quantifiable = False
        while self._peek() is not None:
            start = self._position
            char = self._take()
            quantifiable = self._token(char, quantifiable=quantifiable)
            self._output.append(_PYTHON_END if char == "$" else self._pattern[start : self._position])
        if self._groups:
            raise _RejectedError
        return "".join(self._output)


def portable_source(pattern: str) -> str | None:
    """Check a ``matches`` pattern against the portable dialect.

    Args:
        pattern: The pattern as written in the flag.

    Returns:
        The equivalent source for Python ``re``, to compile with ``re.ASCII | re.DOTALL``, or ``None`` when
        the pattern is outside the portable dialect.
    """
    try:
        return _Tokenizer(pattern).run()
    except _RejectedError:
        return None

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
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

SYNTAX_CHARACTERS: Final = frozenset("^$\\.*+?()[]{}|/")
MAX_REPEAT: Final = 1000
MAX_PATTERN_LENGTH: Final = 1024

_CLASS_SHORTHANDS: Final = frozenset("dDwW")
_BOUNDARIES: Final = frozenset("bB")
_CONTROL_ESCAPES: Final[dict[str, str]] = {"n": "\n", "r": "\r", "t": "\t", "f": "\f", "v": "\v"}
_HEX_DIGITS: Final = frozenset("0123456789abcdefABCDEF")
_DECIMAL_DIGITS: Final = frozenset("0123456789")
_CLASS_DOUBLES: Final = frozenset("&~|-")
_QUANTIFIERS: Final = frozenset("*+?")
_LOOKAHEADS: Final = frozenset("=!")
_FIRST_SURROGATE: Final = 0xD800
_LAST_SURROGATE: Final = 0xDFFF
_HEX_BASE: Final = 16
_BYTE_ESCAPE_LENGTH: Final = 2
_UNIT_ESCAPE_LENGTH: Final = 4
_PYTHON_END: Final = "\\Z"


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


@dataclass
class _Group:
    """An open group while the tokenizer reads its contents.

    Attributes:
        lookahead: Whether the group is a lookahead, which no quantifier may follow.
        complex: Whether the group holds a quantifier or an alternation, so repeating it can backtrack
            exponentially.
    """

    lookahead: bool
    complex: bool = False


class _Tokenizer:
    """Reads a pattern token by token and emits the equivalent Python ``re`` source."""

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
        if letter in _CLASS_SHORTHANDS:
            return True
        if letter in _BOUNDARIES:
            return False
        if self._character_escape(letter) is None:
            raise _RejectedError
        return True

    def _class_atom(self) -> int | None:
        r"""Read one member of a character class.

        Returns:
            The code point of a single character, or ``None`` for a shorthand such as ``\d``.

        Raises:
            _RejectedError: The member is outside the subset.
        """
        char = self._take()
        if char == "\\":
            letter = self._take()
            if letter in _CLASS_SHORTHANDS:
                return None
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
        if self._peek() == "^":
            self._take()
        if self._peek() == "]":
            raise _RejectedError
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
                if low is None or high is None or low > high:
                    raise _RejectedError
                if self._peek() == "-" and self._peek(1) != "]":
                    raise _RejectedError
        self._take()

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

    def _braces(self) -> int | None:
        """Read a ``{n}``, ``{n,}`` or ``{n,m}`` quantifier, after its opening brace.

        Returns:
            The upper bound, or ``None`` when the quantifier has none.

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
        return high

    def _quantifier(self, char: str) -> None:
        """Read the rest of a quantifier and its optional lazy marker.

        Args:
            char: The quantifier's first character.

        Raises:
            _RejectedError: A brace quantifier is malformed, or the quantifier repeats a group that holds a
                quantifier or an alternation.
        """
        high = self._braces() if char == "{" else None if char in "*+" else 1
        if self._complex_atom and (high is None or high > 1):
            raise _RejectedError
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
        return not group.lookahead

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
        if char in _QUANTIFIERS or char == "{":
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
            self._groups.append(_Group(lookahead=self._group_opening()))
            return False
        if char in {"]", "}"}:
            raise _RejectedError
        if char == "|":
            self._mark_complex()
        return char not in {"|", "^", "$"}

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

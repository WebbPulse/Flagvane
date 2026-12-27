/**
 * The portable regular expression dialect of the `matches` operator.
 *
 * A pattern is accepted only when an allowlist tokenizer can read every character of it. The
 * subset is the one that JavaScript `RegExp` (with the `su` flags) and Python `re` (with
 * `re.ASCII | re.DOTALL`) read identically: `$` is the end of the string only, `.` matches any
 * character, `\d`, `\w` and `\b` are ASCII-only, and named groups, inline flags, lookbehind,
 * backreferences, `\s` and identity escapes of non-syntax characters are outside it. The Python
 * SDK's `regex.py` implements the same tokenizer.
 *
 * The dialect also refuses the shapes that make a backtracking engine run in exponential time: a
 * repeating quantifier (anything but `?`, `{0,1}` or `{1}`) on a group that already holds a
 * quantifier or an alternation, such as `(a+)+`, `(a|a)*` or `(a{1000}){1000}`. With no repeat
 * nested in another, the product of nested repeat bounds never exceeds {@link MAX_REPEAT}. A
 * pattern longer than {@link MAX_PATTERN_LENGTH} code points is refused too.
 *
 * @packageDocumentation
 */

/** Characters that may be escaped anywhere to stand for themselves. */
export const SYNTAX_CHARACTERS: ReadonlySet<string> = new Set('^$\\.*+?()[]{}|/');

/** The largest bound a brace quantifier may name. */
export const MAX_REPEAT = 1000;

/** The most code points a pattern may hold. */
export const MAX_PATTERN_LENGTH = 1024;

const CLASS_SHORTHANDS: ReadonlySet<string> = new Set('dDwW');
const BOUNDARIES: ReadonlySet<string> = new Set('bB');
const CONTROL_ESCAPES: ReadonlyMap<string, string> = new Map([
  ['n', '\n'],
  ['r', '\r'],
  ['t', '\t'],
  ['f', '\f'],
  ['v', '\v'],
]);
const HEX_DIGITS = /^[0-9a-fA-F]+$/;
const DECIMAL_DIGITS: ReadonlySet<string> = new Set('0123456789');
const CLASS_DOUBLES: ReadonlySet<string> = new Set('&~|-');
const QUANTIFIERS: ReadonlySet<string> = new Set('*+?');
const LOOKAHEADS: ReadonlySet<string> = new Set('=!');
const FIRST_SURROGATE = 0xd800;
const LAST_SURROGATE = 0xdfff;
const HEX_BASE = 16;
const BYTE_ESCAPE_LENGTH = 2;
const UNIT_ESCAPE_LENGTH = 4;

/**
 * Thrown inside the tokenizer when the pattern leaves the portable subset.
 */
class RejectedError extends Error {}

/**
 * Reports whether a code point is a UTF-16 surrogate.
 *
 * @param codePoint - The code point.
 * @returns Whether it lies in U+D800 to U+DFFF.
 */
function isSurrogate(codePoint: number): boolean {
  return codePoint >= FIRST_SURROGATE && codePoint <= LAST_SURROGATE;
}

/**
 * Returns the code point of a one-code-point string.
 *
 * @param char - The character.
 * @returns Its code point.
 */
function codePoint(char: string): number {
  return char.codePointAt(0) ?? 0;
}

/**
 * An open group while the tokenizer reads its contents.
 */
interface Group {
  /** Whether the group is a lookahead, which no quantifier may follow. */
  readonly lookahead: boolean;
  /** Whether the group holds a quantifier or an alternation, so repeating it can backtrack exponentially. */
  complex: boolean;
}

/**
 * Reads a pattern token by token, code point by code point.
 */
class Tokenizer {
  private readonly chars: readonly string[];
  private position = 0;
  private readonly groups: Group[] = [];
  private complexAtom = false;

  /**
   * Starts reading a pattern.
   *
   * @param pattern - The pattern as written in the flag.
   */
  constructor(pattern: string) {
    this.chars = Array.from(pattern);
  }

  /**
   * Looks ahead without consuming.
   *
   * @param offset - How many characters past the current one to look.
   * @returns The character, or `undefined` past the end of the pattern.
   */
  private peek(offset = 0): string | undefined {
    return this.chars[this.position + offset];
  }

  /**
   * Consumes one character.
   *
   * @returns The character.
   * @throws {@link RejectedError} The pattern ended early.
   */
  private take(): string {
    const char = this.peek();
    if (char === undefined) {
      throw new RejectedError();
    }
    this.position += 1;
    return char;
  }

  /**
   * Consumes a fixed number of hexadecimal digits.
   *
   * @param length - The number of digits.
   * @returns Their value.
   * @throws {@link RejectedError} A digit is missing or not hexadecimal.
   */
  private hex(length: number): number {
    let digits = '';
    for (let index = 0; index < length; index += 1) {
      digits += this.take();
    }
    if (!HEX_DIGITS.test(digits)) {
      throw new RejectedError();
    }
    return Number.parseInt(digits, HEX_BASE);
  }

  /**
   * Reads an escape that stands for one character, after its backslash and letter.
   *
   * @param letter - The character after the backslash.
   * @returns The code point it stands for, or `null` when `letter` starts no character escape.
   * @throws {@link RejectedError} A hexadecimal escape is malformed or names a surrogate.
   */
  private characterEscape(letter: string): number | null {
    const control = CONTROL_ESCAPES.get(letter);
    if (control !== undefined) {
      return codePoint(control);
    }
    if (letter === 'x') {
      return this.hex(BYTE_ESCAPE_LENGTH);
    }
    if (letter === 'u') {
      const value = this.hex(UNIT_ESCAPE_LENGTH);
      if (isSurrogate(value)) {
        throw new RejectedError();
      }
      return value;
    }
    if (SYNTAX_CHARACTERS.has(letter)) {
      return codePoint(letter);
    }
    return null;
  }

  /**
   * Reads an escape outside a character class, after its backslash.
   *
   * @returns Whether a quantifier may follow it.
   * @throws {@link RejectedError} The escape is outside the subset.
   */
  private escape(): boolean {
    const letter = this.take();
    if (CLASS_SHORTHANDS.has(letter)) {
      return true;
    }
    if (BOUNDARIES.has(letter)) {
      return false;
    }
    if (this.characterEscape(letter) === null) {
      throw new RejectedError();
    }
    return true;
  }

  /**
   * Reads one member of a character class.
   *
   * @returns The code point of a single character, or `null` for a shorthand such as `\d`.
   * @throws {@link RejectedError} The member is outside the subset.
   */
  private classAtom(): number | null {
    const char = this.take();
    if (char === '\\') {
      const letter = this.take();
      if (CLASS_SHORTHANDS.has(letter)) {
        return null;
      }
      if (letter === '-') {
        return codePoint(letter);
      }
      const value = this.characterEscape(letter);
      if (value === null) {
        throw new RejectedError();
      }
      return value;
    }
    if (char === '[' || (CLASS_DOUBLES.has(char) && this.peek() === char)) {
      throw new RejectedError();
    }
    return codePoint(char);
  }

  /**
   * Reads a character class, after its opening bracket.
   *
   * @throws {@link RejectedError} The class is empty, unterminated or holds a construct outside
   * the subset.
   */
  private characterClass(): void {
    if (this.peek() === '^') {
      this.take();
    }
    if (this.peek() === ']') {
      throw new RejectedError();
    }
    let first = true;
    while (this.peek() !== ']') {
      const dash = this.peek() === '-';
      const low = this.classAtom();
      if (dash && !first && this.peek() !== ']') {
        throw new RejectedError();
      }
      first = false;
      const after = this.peek(1);
      if (this.peek() === '-' && after !== ']' && after !== undefined) {
        this.take();
        const high = this.classAtom();
        if (low === null || high === null || low > high) {
          throw new RejectedError();
        }
        if (this.peek() === '-' && this.peek(1) !== ']') {
          throw new RejectedError();
        }
      }
    }
    this.take();
  }

  /**
   * Reads what follows an opening parenthesis.
   *
   * @returns Whether the group is a lookahead, which no quantifier may follow.
   * @throws {@link RejectedError} The group is a named group, lookbehind, inline flag or other
   * extension.
   */
  private groupOpening(): boolean {
    if (this.peek() !== '?') {
      return false;
    }
    this.take();
    const kind = this.take();
    if (kind === ':') {
      return false;
    }
    if (LOOKAHEADS.has(kind)) {
      return true;
    }
    throw new RejectedError();
  }

  /**
   * Records that the innermost open group holds a quantifier or an alternation.
   */
  private markComplex(): void {
    const innermost = this.groups.at(-1);
    if (innermost !== undefined) {
      innermost.complex = true;
    }
  }

  /**
   * Consumes the decimal digits of a brace quantifier.
   *
   * @returns Their value.
   * @throws {@link RejectedError} There are no digits or the value exceeds {@link MAX_REPEAT}.
   */
  private repeatBound(): number {
    let digits = '';
    for (
      let next = this.peek();
      next !== undefined && DECIMAL_DIGITS.has(next);
      next = this.peek()
    ) {
      digits += this.take();
    }
    const value = Number.parseInt(digits, 10);
    if (digits === '' || value > MAX_REPEAT) {
      throw new RejectedError();
    }
    return value;
  }

  /**
   * Reads a `{n}`, `{n,}` or `{n,m}` quantifier, after its opening brace.
   *
   * @returns The upper bound, or `null` when the quantifier has none.
   * @throws {@link RejectedError} The quantifier is malformed, out of range or has its bounds
   * reversed.
   */
  private braces(): number | null {
    const low = this.repeatBound();
    let high: number | null = low;
    if (this.peek() === ',') {
      this.take();
      high = null;
      if (this.peek() !== '}') {
        high = this.repeatBound();
        if (high < low) {
          throw new RejectedError();
        }
      }
    }
    if (this.take() !== '}') {
      throw new RejectedError();
    }
    return high;
  }

  /**
   * Reads the rest of a quantifier and its optional lazy marker.
   *
   * @param char - The quantifier's first character.
   * @throws {@link RejectedError} A brace quantifier is malformed, or the quantifier repeats a
   * group that holds a quantifier or an alternation.
   */
  private quantifier(char: string): void {
    let high: number | null = 1;
    if (char === '{') {
      high = this.braces();
    } else if (char === '*' || char === '+') {
      high = null;
    }
    if (this.complexAtom && (high === null || high > 1)) {
      throw new RejectedError();
    }
    if (this.peek() === '?') {
      this.take();
    }
    this.markComplex();
  }

  /**
   * Closes the innermost group, after its closing parenthesis.
   *
   * @returns Whether a quantifier may follow the group.
   * @throws {@link RejectedError} No group is open.
   */
  private closeGroup(): boolean {
    const group = this.groups.pop();
    if (group === undefined) {
      throw new RejectedError();
    }
    if (group.complex) {
      this.markComplex();
    }
    this.complexAtom = group.complex;
    return !group.lookahead;
  }

  /**
   * Reads one token outside a character class, after its first character.
   *
   * @param char - The token's first character.
   * @param quantifiable - Whether a quantifier may follow the previous token.
   * @returns Whether a quantifier may follow this token.
   * @throws {@link RejectedError} The token is outside the subset.
   */
  private token(char: string, quantifiable: boolean): boolean {
    if (char === ')') {
      return this.closeGroup();
    }
    if (QUANTIFIERS.has(char) || char === '{') {
      if (!quantifiable) {
        throw new RejectedError();
      }
      this.quantifier(char);
      this.complexAtom = false;
      return false;
    }
    this.complexAtom = false;
    if (char === '\\') {
      return this.escape();
    }
    if (char === '[') {
      this.characterClass();
      return true;
    }
    if (char === '(') {
      this.groups.push({ lookahead: this.groupOpening(), complex: false });
      return false;
    }
    if (char === ']' || char === '}') {
      throw new RejectedError();
    }
    if (char === '|') {
      this.markComplex();
    }
    return char !== '|' && char !== '^' && char !== '$';
  }

  /**
   * Reads the whole pattern.
   *
   * @throws {@link RejectedError} The pattern is outside the subset.
   */
  run(): void {
    if (
      this.chars.length > MAX_PATTERN_LENGTH ||
      this.chars.some((char) => isSurrogate(codePoint(char)))
    ) {
      throw new RejectedError();
    }
    let quantifiable = false;
    for (let char = this.peek(); char !== undefined; char = this.peek()) {
      this.take();
      quantifiable = this.token(char, quantifiable);
    }
    if (this.groups.length > 0) {
      throw new RejectedError();
    }
  }
}

/**
 * Checks a `matches` pattern against the portable dialect.
 *
 * @param pattern - The pattern as written in the flag.
 * @returns The source for JavaScript `RegExp`, to compile with the `su` flags, or `null` when the
 * pattern is outside the portable dialect. The JavaScript source is the pattern itself.
 * @throws {Error} Whatever the tokenizer throws other than its own rejection.
 */
export function portableSource(pattern: string): string | null {
  try {
    new Tokenizer(pattern).run();
  } catch (error) {
    if (error instanceof RejectedError) {
      return null;
    }
    throw error;
  }
  return pattern;
}

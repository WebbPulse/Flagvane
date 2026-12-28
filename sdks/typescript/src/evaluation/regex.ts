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
 * `matches` only asks whether a pattern is found, so `*` and `+` on the first or last atom of an
 * alternative of the whole pattern are redundant and are read as `{0}` and `{1}`, and `^` before a
 * leading `.*` or `$` after a trailing `.*` is dropped. `^.*foo.*$` therefore searches for `foo`, and
 * is accepted.
 *
 * The dialect also refuses patterns that a backtracking engine can take too long to search with:
 *
 * - A repeating quantifier (anything but `?`, `{0,1}` or `{1}`) on a group that already holds a
 *   quantifier, an alternation or a lookahead, such as `(a+)+`, `(a|a)*` or `(a{1000}){1000}`. The
 *   exception is a group of one atom and one quantified atom that share no character, such as
 *   `(?:-[a-z0-9]+)*`: its first atom marks where every repeat starts, so text divides into repeats in
 *   one way only. It counts as {@link DELIMITED_PATHS} paths, and does not overlap
 *   a quantifier right before it that cannot match its first atom.
 * - Two long quantifiers (`*`, `+`, `{n,}` or a bound above {@link MAX_SHORT_REPEAT}) that can match
 *   a common character, when every atom between them can match a character both can, such as
 *   `ba*a*c`, `x.*x.*x` or `a{0,99}a{0,99}`. `a*b*`, `[a-z]+-[a-z]+` and `[a-z.]+@[a-z.]+` are
 *   accepted. A pattern whose every alternative starts with `^` is tried from one place only, so it
 *   may hold two such quantifiers but not three: `^[^@]+@[^@]+\.[^@]+$` is accepted.
 * - Short quantifiers, optional atoms and overlapping alternatives that together give more than
 *   {@link MAX_PATHS} ways to reach one point of the pattern, such as `a?` twelve times or
 *   `a?a?a?b\w+`, counting a long quantifier as {@link LONG_PATHS}. An anchored pattern
 *   may have {@link ANCHORED_PATHS}, but there short quantifiers multiply the paths of long ones.
 * - A long quantifier followed by more than {@link MAX_ABSORBED} atoms that can all match one of its
 *   characters. Short quantifiers and overlapping alternatives may be followed by more, the fewer
 *   paths they give, and an exact repeat such as `a{3}` counts as that many atoms.
 * - More than {@link MAX_SCANS} lookaheads that hold a quantifier.
 * - More than eight quantifiers whose end is still open at one point, such as `a*b*c*d*e*f*g*h*i*`.
 * - More than {@link MAX_WORK} estimated work in total. Every atom, assertion, alternative and
 *   quantifier costs a weight times the ways to reach it, and the costs add up over the whole
 *   pattern, lookaheads included. Atoms that can match characters above U+FFFF, counted repeats and
 *   repeated groups weigh the most, so `\d\w*\d{3}-` is accepted and `\d\w*\d{4}-` is not. A long
 *   quantifier after more than {@link MAX_SIZE} groups, classes and repeats weighs double. An anchored
 *   pattern may have {@link LONG_PATHS} times as much.
 *
 * A pattern longer than {@link MAX_PATTERN_LENGTH} code points is refused too. These limits bound a
 * search only on a short attribute, so `matches` never matches one longer than
 * {@link MAX_SUBJECT_LENGTH} code points.
 *
 * @packageDocumentation
 */

/** Characters that may be escaped anywhere to stand for themselves. */
export const SYNTAX_CHARACTERS: ReadonlySet<string> = new Set('^$\\.*+?()[]{}|/');

/** The largest bound a brace quantifier may name. */
export const MAX_REPEAT = 1000;

/** The most code points a pattern may hold. */
export const MAX_PATTERN_LENGTH = 1024;

/** The most code points an attribute that `matches` searches may hold. */
export const MAX_SUBJECT_LENGTH = 1024;

/** The largest bound of a short quantifier; one with a larger bound or none is long. */
export const MAX_SHORT_REPEAT = 10;

/** How many paths a long quantifier counts as. */
export const LONG_PATHS = 1024;

/** How many paths a repeated group that one atom delimits counts as. */
export const DELIMITED_PATHS = 2 * LONG_PATHS;

/** The most paths a search may have to one point of a pattern. */
export const MAX_PATHS = 3072;

/** The most paths to one point of a pattern anchored with `^`, which is tried from one place only. */
export const ANCHORED_PATHS = LONG_PATHS * LONG_PATHS;

/** The most atoms after a long quantifier that may match one of its characters. */
export const MAX_ABSORBED = 16;

/** The most lookaheads holding a quantifier. */
export const MAX_SCANS = 8;

/** The most estimated work of a search, in weighted steps from one starting point. */
export const MAX_WORK = 56 * LONG_PATHS;

const TOKEN = /\\.|\[\^?(?:\\.|[^\]\\])*\]|./gsu;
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
const MAX_RUNS = 8;
const MAX_SEPARATORS = 64;
const DELIMITED_ATOMS = 2;
const CLASS_DOUBLES: ReadonlySet<string> = new Set('&~|-');
const SYMBOL_BOUNDS: ReadonlyMap<string, Bounds> = new Map([
  ['*', [0, Infinity]],
  ['+', [1, Infinity]],
  ['?', [0, 1]],
]);
const LOOKAHEADS: ReadonlySet<string> = new Set('=!');
const FIRST_SURROGATE = 0xd800;
const LAST_SURROGATE = 0xdfff;
const HEX_BASE = 16;
const BYTE_ESCAPE_LENGTH = 2;
const UNIT_ESCAPE_LENGTH = 4;
const LAST_CODE_POINT = 0x10ffff;
const LAST_NARROW = 0xffff;
const UNROLLED_REPEATS = 3;
const NARROW_ATOM = 4;
const WIDE_ATOM = 14;
const LONG_WEIGHTS: Weights = [12, 19];
const LONG_COUNTED_WEIGHTS: Weights = [23, 33];
const DELIMITED_WEIGHTS: Weights = [17, 19];
const OPTIONAL_WEIGHTS: Weights = [7, 17];
const UNROLLED_WEIGHTS: Weights = [12, 27];
const SHORT_COUNTED_WEIGHTS: Weights = [26, 52];
const BOUNDARY = 10;
const BRANCH = 6;
const EDGE = 2;
const CAPTURE = 15;
const SKIPPED_ATOM = 5;
const SKIPPED_GROUP = 14;
const MAX_SIZE = 24;
const GROUP_SIZE = 2;
const LOOKAHEAD_SIZE = 2;
const TOKEN_SIZES: ReadonlyMap<string, number> = new Map([
  ['(', GROUP_SIZE],
  ['|', 2],
  ...Array.from('[\\.^$*+?{', (char): [string, number] => [char, 1]),
]);
const GROUP_WEIGHTS: Readonly<Record<GroupKind, number>> = {
  plain: BRANCH,
  capture: CAPTURE,
  lookahead: 15,
};

/** The kind of a group, where no quantifier may follow a lookahead. */
type GroupKind = 'plain' | 'capture' | 'lookahead';

/** The weights of a quantifier whose atom is narrow, and of one whose atom is wide. */
type Weights = readonly [narrow: number, wide: number];

/** The fewest and most repeats of a quantifier, the most being `Infinity` when it has no limit. */
type Bounds = readonly [low: number, high: number];

/** An inclusive range of code points. */
type CharRange = readonly [low: number, high: number];

/** The characters an atom can match, as sorted, disjoint ranges. */
type CharSet = readonly CharRange[];

const ANYTHING: CharSet = [[0, LAST_CODE_POINT]];
const DIGITS: CharSet = [[0x30, 0x39]];
const WORD: CharSet = [
  [0x30, 0x39],
  [0x41, 0x5a],
  [0x5f, 0x5f],
  [0x61, 0x7a],
];
const SHORTHANDS: ReadonlyMap<string, CharSet> = new Map([
  ['d', DIGITS],
  ['D', complement(DIGITS)],
  ['w', WORD],
  ['W', complement(WORD)],
]);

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
 * Builds the set holding one character.
 *
 * @param value - The character's code point.
 * @returns The set.
 */
function single(value: number): CharSet {
  return [[value, value]];
}

/**
 * Merges ranges in any order, overlapping or not, into one set.
 *
 * @param ranges - Inclusive code point ranges.
 * @returns The set of every character in any range.
 */
function union(ranges: readonly CharRange[]): CharSet {
  const merged: CharRange[] = [];
  for (const [low, high] of [...ranges].sort((left, right) => left[0] - right[0])) {
    const last = merged.at(-1);
    if (last !== undefined && low <= last[1] + 1) {
      merged[merged.length - 1] = [last[0], Math.max(last[1], high)];
    } else {
      merged.push([low, high]);
    }
  }
  return merged;
}

/**
 * Builds the set of every character outside a set.
 *
 * @param chars - The set.
 * @returns Its complement.
 */
function complement(chars: CharSet): CharSet {
  const gaps: CharRange[] = [];
  let start = 0;
  for (const [low, high] of chars) {
    if (start < low) {
      gaps.push([start, low - 1]);
    }
    start = high + 1;
  }
  if (start <= LAST_CODE_POINT) {
    gaps.push([start, LAST_CODE_POINT]);
  }
  return gaps;
}

/**
 * Builds the set of the characters two sets share.
 *
 * @param left - One set.
 * @param right - The other set.
 * @returns The characters in both, empty when there are none.
 */
function intersect(left: CharSet, right: CharSet): CharSet {
  return left.flatMap(([low, high]) =>
    right
      .filter(([otherLow, otherHigh]) => low <= otherHigh && otherLow <= high)
      .map(([otherLow, otherHigh]): CharRange => [
        Math.max(low, otherLow),
        Math.min(high, otherHigh),
      ]),
  );
}

/**
 * Reports whether two sets share a character.
 *
 * @param left - One set.
 * @param right - The other set.
 * @returns Whether any character is in both.
 */
function overlap(left: CharSet, right: CharSet): boolean {
  return intersect(left, right).length > 0;
}

/**
 * A quantifier that may have ended anywhere up to the current position.
 */
interface Run {
  /** The characters its atom can match. */
  readonly chars: CharSet;
  /** How many ways a search can leave it from one starting point. */
  readonly paths: number;
  /** The first atoms read since, each narrowed to `chars`. */
  readonly separators: readonly CharSet[];
  /** How many atoms were read since. */
  readonly absorbed: number;
}

/**
 * Reports whether one more atom can add a step for every way to leave a quantifier.
 *
 * Atoms that share no character match any one position of the text at most once between them, so only
 * the first two of them add steps.
 *
 * @param run - The quantifier.
 * @param atom - The characters the atom can match.
 * @returns Whether it can.
 */
function rereads({ chars, separators, absorbed }: Run, atom: CharSet): boolean {
  if (separators.length < DELIMITED_ATOMS || absorbed > separators.length) {
    return true;
  }
  const shared = intersect(chars, atom);
  return separators.some((separator) => intersect(separator, shared).length > 0);
}

/**
 * Reads one more atom after a quantifier.
 *
 * @param run - The quantifier.
 * @param atom - The characters the atom can match.
 * @param budget - The most paths times atoms read since that the quantifier may have.
 * @returns The run past the atom, in a list that is empty when the atom fixes where the quantifier
 * ended.
 * @throws {@link RejectedError} Too many atoms can match one of the quantifier's characters.
 */
function absorb(
  { chars, paths, separators, absorbed }: Run,
  atom: CharSet,
  budget: number,
): readonly Run[] {
  const shared = intersect(chars, atom);
  if (shared.length === 0) {
    return [];
  }
  const total = absorbed + 1;
  if (paths * total > budget) {
    const alike = separators.filter((separator) => overlap(separator, shared)).length;
    if (paths * (alike + total - separators.length) > budget) {
      throw new RejectedError();
    }
  }
  return [
    {
      chars,
      paths,
      separators: separators.length < MAX_SEPARATORS ? [...separators, shared] : separators,
      absorbed: total,
    },
  ];
}

/**
 * Reports whether a repeat of an atom can match what a quantifier and the atoms since could.
 *
 * @param run - The quantifier.
 * @param atom - The characters the repeated atom can match.
 * @returns Whether text can move between the two quantifiers.
 */
function links(run: Run, atom: CharSet): boolean {
  const shared = intersect(run.chars, atom);
  return shared.length > 0 && run.separators.every((separator) => overlap(separator, shared));
}

/**
 * Reports whether a delimiter can only match right where a quantifier stops.
 *
 * @param run - The quantifier.
 * @param delimiter - The characters that start every repeat of the group that comes next.
 * @returns Whether the group follows the quantifier directly and the quantifier cannot match its
 * delimiter.
 */
function endsAt(run: Run, delimiter: CharSet): boolean {
  return run.absorbed === 0 && intersect(run.chars, delimiter).length === 0;
}

/**
 * Combines the runs that match the same characters, keeping the worst case of each.
 *
 * @param runs - The runs.
 * @returns One run for each set of characters.
 * @throws {@link RejectedError} More runs are left than the analysis follows.
 */
function merge(runs: readonly Run[]): readonly Run[] {
  const kept = new Map<string, Run>();
  for (const run of runs) {
    const key = String(run.chars);
    const other = kept.get(key) ?? run;
    const split = other.separators.findIndex(
      (separator, index) => String(separator) !== String(run.separators[index]),
    );
    kept.set(key, {
      chars: run.chars,
      paths: Math.max(other.paths, run.paths),
      separators: split < 0 ? other.separators : other.separators.slice(0, split),
      absorbed: Math.max(other.absorbed, run.absorbed),
    });
  }
  if (kept.size > MAX_RUNS) {
    throw new RejectedError();
  }
  return [...kept.values()];
}

/**
 * Counts the alternatives of a group that can match at the same place.
 *
 * @param leads - The first atoms of each alternative.
 * @returns The most alternatives that no early atom tells apart, at least one.
 */
function countAlternatives(leads: readonly (readonly CharSet[])[]): number {
  return leads.reduce((most, lead, index) => {
    const alike = leads.slice(0, index).filter((other) =>
      other.every((chars, position) => {
        const rival = lead[position];
        return rival === undefined || overlap(chars, rival);
      }),
    );
    return Math.max(most, alike.length + 1);
  }, 1);
}

/**
 * An open group while the tokenizer reads its contents.
 */
interface Group {
  /** The kind of group, where no quantifier may follow a lookahead. */
  readonly kind: GroupKind;
  /** Whether the group holds a quantifier, an alternation or a lookahead, so repeating it can backtrack exponentially. */
  complex: boolean;
  /** The live runs where the group opened. */
  readonly entry: readonly Run[];
  /** The live runs at the end of each alternative read so far. */
  readonly exits: Run[];
  /** The characters the group's atoms can match. */
  readonly consumed: CharRange[];
  /** The first atoms of each finished alternative. */
  readonly leads: (readonly CharSet[])[];
  /** The first atoms of the current alternative. */
  lead: CharSet[];
  /** Whether the next atom belongs to the current alternative's first atoms. */
  leading: boolean;
  /** The characters of each atom read so far, a nested group counting as one. */
  readonly atoms: CharSet[];
  /** Whether the group so far is one atom, then one quantified atom that shares no character with it. */
  delimited: boolean;
  /** The work of the pattern up to where the group opened. */
  readonly work: number;
  /** The size of the pattern up to where the group opened. */
  readonly size: number;
}

/**
 * Opens a group.
 *
 * @param kind - The kind of group.
 * @param entry - The live runs where it opens.
 * @param work - The work of the pattern up to where the group opens.
 * @param size - The size of the pattern up to where the group opens.
 * @returns The group.
 */
function openGroup(kind: GroupKind, entry: readonly Run[], work: number, size: number): Group {
  return {
    size,
    work,
    kind,
    complex: false,
    entry,
    exits: [],
    consumed: [],
    leads: [],
    lead: [],
    leading: true,
    atoms: [],
    delimited: false,
  };
}

/**
 * Reports whether a set holds a character that UTF-16 stores as two units.
 *
 * @param chars - The set.
 * @returns Whether any character in it is above U+FFFF.
 */
function isWide(chars: CharSet): boolean {
  return chars.some(([, high]) => high > LAST_NARROW);
}

/**
 * Weighs one repeat of a quantified atom.
 *
 * @param chars - The characters the atom can match.
 * @param bounds - The fewest and most repeats.
 * @param group - The kind of group the atom is, or `undefined` when it is not a group.
 * @returns The weight, higher when an engine has to count the repeats or to restore a group.
 */
function repeatWeight(chars: CharSet, [low, high]: Bounds, group: GroupKind | undefined): number {
  const repeats = high === Infinity ? low : high;
  let weights = repeats <= UNROLLED_REPEATS ? UNROLLED_WEIGHTS : SHORT_COUNTED_WEIGHTS;
  if (high > MAX_SHORT_REPEAT) {
    weights = repeats <= UNROLLED_REPEATS ? LONG_WEIGHTS : LONG_COUNTED_WEIGHTS;
  } else if (repeats <= 1) {
    weights = OPTIONAL_WEIGHTS;
  }
  const wide = isWide(chars) ? 1 : 0;
  if (group === undefined) {
    return low === 1 && high === 1 ? 0 : weights[wide];
  }
  const grouped = Math.max(weights[wide], LONG_COUNTED_WEIGHTS[wide]);
  return group === 'capture' ? grouped + CAPTURE : grouped;
}

/**
 * Records an atom or a nested group.
 *
 * @param group - The group that holds it.
 * @param chars - The characters it can match.
 */
function readAtom(group: Group, chars: CharSet): void {
  group.consumed.push(...chars);
  group.atoms.push(chars);
  group.delimited = false;
}

/**
 * Records a quantifier on the last atom.
 *
 * @param group - The group that holds it.
 */
function readQuantifier(group: Group): void {
  const [first, second, ...rest] = group.atoms;
  group.delimited =
    !group.complex &&
    first !== undefined &&
    second !== undefined &&
    rest.length === 0 &&
    intersect(first, second).length === 0;
  group.complex = true;
}

/**
 * Records an alternation, a lookahead or a complex group.
 *
 * @param group - The group that holds it.
 */
function markComplex(group: Group): void {
  group.complex = true;
  group.delimited = false;
}

/**
 * Reads a pattern token by token, code point by code point.
 *
 * `runs` holds the quantifiers whose end is still ambiguous at the current position, and
 * `beforeAtom` is its value before the last atom. `ambiguity` is how many ways linked quantifiers can
 * divide the text read so far, which multiplies the cost of whatever follows. `work` estimates the
 * steps of a whole search, `atomGroup` is the kind of group the last atom is, if any, and `groupWork`
 * the work inside that group. `workBeforeAtom` is the work without the last atom, for a repeat of
 * zero. `size` counts the parts read so far other than plain characters, with an exact or bounded
 * repeat counting up to {@link UNROLLED_REPEATS} times, and `atomSize` is the last atom's share.
 * `group` is the innermost open group, or stands for the whole pattern, and `outer` holds the groups
 * around it.
 */
class Tokenizer {
  private readonly chars: readonly string[];
  private position = 0;
  private readonly outer: Group[] = [];
  private group = openGroup('plain', [], 0, 0);
  private complexAtom = false;
  private delimiter: CharSet | undefined;
  private runs: readonly Run[] = [];
  private beforeAtom: readonly Run[] = [];
  private atom: CharSet = [];
  private alternatives = 1;
  private mostPaths = 1;
  private ambiguity = 1;
  private scans = 0;
  private tail = 0;
  private readonly maxPaths: number;
  private readonly maxAbsorbed: number;
  private work = 0;
  private groupWork = 0;
  private atomGroup: GroupKind | undefined;
  private workBeforeAtom = 0;
  private size = 0;
  private atomSize = 0;
  private readonly maxWork: number;

  /**
   * Starts reading a pattern.
   *
   * @param pattern - The pattern, with its redundant ends dropped.
   * @param anchored - Whether to judge the pattern as one tried from a single place.
   */
  constructor(
    pattern: string,
    private readonly anchored: boolean,
  ) {
    this.chars = Array.from(pattern);
    this.maxPaths = anchored ? ANCHORED_PATHS : MAX_PATHS;
    this.maxAbsorbed = MAX_ABSORBED * (anchored ? ANCHORED_PATHS : LONG_PATHS);
    this.maxWork = MAX_WORK * (anchored ? LONG_PATHS : 1);
  }

  /**
   * Adds the cost of one part of the pattern to the work of a search.
   *
   * A long quantifier has fewer ways to end the further along the text a search starts, half of them
   * on average, so ways that come from short quantifiers alone count double.
   *
   * @param weight - The cost of reaching the part once.
   * @param paths - The ways to reach it, not counting overlapping alternatives.
   * @throws {@link RejectedError} A search could take too much work.
   */
  private spend(weight: number, paths: number): void {
    const ways = paths * this.alternatives;
    this.work += weight * (ways >= LONG_PATHS ? ways : 2 * ways);
    if (this.work > this.maxWork) {
      throw new RejectedError();
    }
  }

  /**
   * Counts the ways a search can reach the current position from one starting point.
   *
   * @returns The ways, not counting overlapping alternatives.
   */
  private reach(): number {
    return Math.max(this.ambiguity, ...this.runs.map((run) => run.paths));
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
    const shorthand = SHORTHANDS.get(letter);
    if (shorthand !== undefined) {
      this.consume(shorthand);
      return true;
    }
    if (BOUNDARIES.has(letter)) {
      this.spend(BOUNDARY, this.reach());
      return false;
    }
    const value = this.characterEscape(letter);
    if (value === null) {
      throw new RejectedError();
    }
    this.consume(single(value));
    return true;
  }

  /**
   * Reads one member of a character class.
   *
   * @returns The code point of a single character, or the characters of a shorthand such as `\d`.
   * @throws {@link RejectedError} The member is outside the subset.
   */
  private classAtom(): number | CharSet {
    const char = this.take();
    if (char === '\\') {
      const letter = this.take();
      const shorthand = SHORTHANDS.get(letter);
      if (shorthand !== undefined) {
        return shorthand;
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
    const negated = this.peek() === '^';
    if (negated) {
      this.take();
    }
    if (this.peek() === ']') {
      throw new RejectedError();
    }
    const members: CharRange[] = [];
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
        if (typeof low !== 'number' || typeof high !== 'number' || low > high) {
          throw new RejectedError();
        }
        if (this.peek() === '-' && this.peek(1) !== ']') {
          throw new RejectedError();
        }
        members.push([low, high]);
      } else {
        members.push(...(typeof low === 'number' ? single(low) : low));
      }
    }
    this.take();
    const chars = union(members);
    this.consume(negated ? complement(chars) : chars);
  }

  /**
   * Reads what follows an opening parenthesis.
   *
   * @returns The kind of group, where no quantifier may follow a lookahead.
   * @throws {@link RejectedError} The group is a named group, lookbehind, inline flag or other
   * extension.
   */
  private groupOpening(): GroupKind {
    if (this.peek() !== '?') {
      return 'capture';
    }
    this.take();
    const kind = this.take();
    if (kind === ':') {
      return 'plain';
    }
    if (LOOKAHEADS.has(kind)) {
      return 'lookahead';
    }
    throw new RejectedError();
  }

  /**
   * Records an atom that matches one character.
   *
   * @param chars - The characters the atom can match.
   * @throws {@link RejectedError} Too many atoms follow overlapping alternatives, or can match a
   * character of an earlier quantifier, or a search could take too much work.
   */
  private consume(chars: CharSet): void {
    this.workBeforeAtom = this.work;
    const reread = this.runs.filter((run) => rereads(run, chars));
    const paths = Math.max(this.ambiguity, ...reread.map((run) => run.paths));
    this.spend(isWide(chars) ? WIDE_ATOM : NARROW_ATOM, paths);
    this.groupWork = 0;
    this.atomSize = 1;
    this.atomGroup = undefined;
    this.beforeAtom = this.runs;
    this.atom = chars;
    this.runs = this.absorbAtom(this.runs);
    readAtom(this.group, chars);
    if (this.group.leading) {
      this.group.lead.push(chars);
    }
  }

  /**
   * Reads the last atom once more after some runs and after the overlapping alternatives so far.
   *
   * @param runs - The runs.
   * @returns The runs the atom leaves open.
   * @throws {@link RejectedError} Too many atoms follow overlapping alternatives, or can match a
   * character of an earlier quantifier.
   */
  private absorbAtom(runs: readonly Run[]): readonly Run[] {
    this.tail += Number(this.alternatives > 1);
    if (this.alternatives * this.tail > this.maxAbsorbed) {
      throw new RejectedError();
    }
    const budget = Math.floor(this.maxAbsorbed / this.alternatives);
    return runs.flatMap((run) => absorb(run, this.atom, budget));
  }

  /**
   * Starts another alternative of the innermost open group, or of the whole pattern.
   *
   * @throws {@link RejectedError} A search could take too much work.
   */
  private nextAlternative(): void {
    const { group } = this;
    group.exits.push(...this.runs);
    group.leads.push(group.lead);
    group.lead = [];
    group.leading = true;
    this.runs = group.entry;
    this.spend(BRANCH, this.reach());
  }

  /**
   * Multiplies the paths through the pattern by those a finished group adds.
   *
   * @param group - The group, or the whole pattern.
   * @throws {@link RejectedError} A search could take too many paths through the pattern.
   */
  private finishAlternatives(group: Group): void {
    this.alternatives *= countAlternatives([...group.leads, group.lead]);
    if (this.alternatives * this.mostPaths > this.maxPaths) {
      throw new RejectedError();
    }
  }

  /**
   * Applies a quantifier to the last atom.
   *
   * @param bounds - The fewest and most repeats.
   * @param delimiter - The characters that start every repeat, when the atom is a delimited group.
   * @throws {@link RejectedError} A search could take too many paths through the quantifier, or
   * too much work.
   */
  private repeatAtom([low, high]: Bounds, delimiter?: CharSet): void {
    const { atom, beforeAtom, group } = this;
    const counted = high > MAX_SHORT_REPEAT ? LONG_PATHS : high - low + 1;
    const own = delimiter === undefined ? counted : DELIMITED_PATHS;
    let linked = 1;
    let apart = 1;
    for (const run of beforeAtom) {
      if (links(run, atom) && !(delimiter && endsAt(run, delimiter))) {
        linked = Math.max(linked, run.paths);
      } else {
        apart = Math.max(apart, run.paths);
      }
    }
    const crossing = this.anchored ? linked * this.ambiguity : Math.max(linked, this.ambiguity);
    const paths = own * crossing;
    this.ambiguity *= Math.min(own, linked);
    this.mostPaths = Math.max(this.mostPaths, paths, apart * this.ambiguity);
    if (this.mostPaths > this.maxPaths) {
      throw new RejectedError();
    }
    const short = high > MAX_SHORT_REPEAT ? 1 : high;
    if (high === 0) {
      this.work = this.workBeforeAtom;
    }
    const repeats = high === Infinity ? low : high;
    this.size += this.atomSize * Math.max(Math.min(repeats, UNROLLED_REPEATS) - 1, 0);
    const weight = this.weighRepeat([low, high], delimiter !== undefined);
    this.spend(weight, Math.max(paths, short * crossing, apart));
    this.spend(Math.max(short - 1, 0), this.groupWork);
    let past = this.runs;
    for (let repeat = 1; repeat < short; repeat += 1) {
      past = this.absorbAtom(past);
    }
    const runs = [...past];
    if (low === 0) {
      runs.push(...beforeAtom);
    }
    if (low !== high) {
      runs.push({ chars: atom, paths, separators: [], absorbed: 0 });
    }
    this.runs = merge(runs);
    if (group.leading && low === 0) {
      group.lead.pop();
    }
    group.leading = false;
  }

  /**
   * Weighs one repeat of the last atom.
   *
   * Some engines run a long quantifier at half speed when many parts come before it.
   *
   * @param bounds - The fewest and most repeats.
   * @param delimited - Whether the atom is a delimited group.
   * @returns The weight.
   */
  private weighRepeat(bounds: Bounds, delimited: boolean): number {
    if (bounds[1] === 0) {
      return this.atomGroup === undefined ? SKIPPED_ATOM : SKIPPED_GROUP;
    }
    const weight = delimited
      ? DELIMITED_WEIGHTS[isWide(this.atom) ? 1 : 0]
      : repeatWeight(this.atom, bounds, this.atomGroup);
    return bounds[1] > MAX_SHORT_REPEAT && this.size > MAX_SIZE ? 2 * weight : weight;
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
   * @returns The fewest and most repeats.
   * @throws {@link RejectedError} The quantifier is malformed, out of range or has its bounds
   * reversed.
   */
  private braces(): Bounds {
    const low = this.repeatBound();
    let high = low;
    if (this.peek() === ',') {
      this.take();
      high = Infinity;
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
    return [low, high];
  }

  /**
   * Reads the rest of a quantifier and its optional lazy marker.
   *
   * @param char - The quantifier's first character.
   * @throws {@link RejectedError} A brace quantifier is malformed, the quantifier repeats a group
   * that holds a quantifier, an alternation or a lookahead and is not delimited, or a search could
   * take too many paths through it.
   */
  private quantifier(char: string): void {
    const bounds = SYMBOL_BOUNDS.get(char) ?? this.braces();
    if (this.complexAtom && bounds[1] > 1) {
      if (this.delimiter === undefined) {
        throw new RejectedError();
      }
      this.repeatAtom([bounds[0], Infinity], this.delimiter);
    } else {
      this.repeatAtom(bounds);
    }
    if (this.peek() === '?') {
      this.take();
    }
    readQuantifier(this.group);
  }

  /**
   * Closes the innermost group, after its closing parenthesis.
   *
   * @returns Whether a quantifier may follow the group.
   * @throws {@link RejectedError} No group is open, or a search could take too many paths through
   * this one.
   */
  private closeGroup(): boolean {
    const { group } = this;
    const parent = this.outer.pop();
    if (parent === undefined) {
      throw new RejectedError();
    }
    this.group = parent;
    this.finishAlternatives(group);
    if (group.complex || group.kind === 'lookahead') {
      markComplex(parent);
    }
    this.complexAtom = group.complex;
    this.delimiter = group.delimited ? group.atoms[0] : undefined;
    this.beforeAtom = group.entry;
    this.groupWork = Math.floor((this.work - group.work) / this.alternatives);
    this.workBeforeAtom = group.work;
    this.atomSize = this.size - group.size;
    this.atomGroup = group.kind;
    if (group.kind === 'lookahead') {
      this.runs = group.entry;
      this.scans += group.complex ? 1 : 0;
      if (this.scans > MAX_SCANS) {
        throw new RejectedError();
      }
      return false;
    }
    this.runs = merge([...group.exits, ...this.runs]);
    this.atom = union(group.consumed);
    readAtom(parent, this.atom);
    return true;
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
    this.size += TOKEN_SIZES.get(char) ?? 0;
    if (char === ')') {
      return this.closeGroup();
    }
    if (SYMBOL_BOUNDS.has(char) || char === '{') {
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
      this.group.leading = false;
      this.outer.push(this.group);
      const kind = this.groupOpening();
      this.size += kind === 'lookahead' ? LOOKAHEAD_SIZE : 0;
      const work = this.work;
      const size = this.size - GROUP_SIZE;
      this.spend(GROUP_WEIGHTS[kind], this.reach());
      this.group = openGroup(kind, this.runs, work, size);
      return false;
    }
    if (char === ']' || char === '}') {
      throw new RejectedError();
    }
    if (char === '|') {
      markComplex(this.group);
      this.nextAlternative();
    }
    if (char === '^' || char === '$') {
      this.spend(EDGE, this.reach());
    }
    const matchesCharacter = char !== '|' && char !== '^' && char !== '$';
    if (matchesCharacter) {
      this.consume(char === '.' ? ANYTHING : single(codePoint(char)));
    }
    return matchesCharacter;
  }

  /**
   * Reads the whole pattern.
   *
   * @throws {@link RejectedError} The pattern is outside the subset.
   */
  run(): void {
    let quantifiable = false;
    for (let char = this.peek(); char !== undefined; char = this.peek()) {
      this.take();
      quantifiable = this.token(char, quantifiable);
    }
    if (this.outer.length > 0) {
      throw new RejectedError();
    }
    this.finishAlternatives(this.group);
  }
}

/**
 * Rewrites a `*` or `+` to the fewest repeats it allows. The atom stays, so the tokenizer still
 * reads it and still refuses whatever it would have refused.
 *
 * @param tokens - The tokens of an alternative, changed in place.
 * @param index - The quantifier's index.
 * @returns Whether what lies beyond the atom is now at the end of the alternative too.
 */
function limit(tokens: string[], index: number): boolean {
  const optional = tokens[index] === '*';
  tokens[index] = optional ? '{0}' : '{1}';
  return optional;
}

/**
 * Drops what is redundant at the ends of one alternative of the whole pattern.
 *
 * @param tokens - The alternative's tokens, changed in place.
 */
function trim(tokens: string[]): void {
  const repeats = (index: number): boolean => tokens[index] === '*' || tokens[index] === '+';
  if (tokens[0] === '^' && tokens[1] === '.' && repeats(2)) {
    tokens.shift();
  }
  if (tokens.at(-1) === '$') {
    const repeat = tokens.length - (tokens.at(-2) === '?' ? 3 : 2);
    if (tokens[repeat - 1] === '.' && repeats(repeat)) {
      tokens.pop();
    }
  }
  let index = 1;
  while (repeats(index) && tokens[index - 1] !== '^' && limit(tokens, index)) {
    index += tokens[index + 1] === '?' ? 3 : 2;
  }
  index = tokens.length - (tokens.at(-1) === '?' ? 2 : 1);
  while (index > 0 && repeats(index) && tokens[index - 1] !== ')' && limit(tokens, index)) {
    index -= tokens[index - 2] === '?' ? 3 : 2;
  }
}

/**
 * Drops the redundant ends of a pattern, which leaves whether it is found anywhere unchanged.
 *
 * @param pattern - The pattern as written in the flag.
 * @returns The simplified pattern, and whether every alternative of it starts with `^`.
 */
function simplify(pattern: string): readonly [source: string, anchored: boolean] {
  let tokens: string[] = [];
  const alternatives = [tokens];
  let depth = 0;
  for (const token of pattern.match(TOKEN) ?? []) {
    depth += Number(token === '(') - Number(token === ')');
    if (token === '|' && depth === 0) {
      tokens = [];
      alternatives.push(tokens);
    } else {
      tokens.push(token);
    }
  }
  alternatives.forEach(trim);
  return [
    alternatives.map((alternative) => alternative.join('')).join('|'),
    alternatives.every(([first]) => first === '^'),
  ];
}

/**
 * Checks a `matches` pattern against the portable dialect.
 *
 * @param pattern - The pattern as written in the flag.
 * @returns Source for JavaScript `RegExp` that is found in the same strings, to compile with the
 * `su` flags, or `null` when the pattern is outside the portable dialect.
 * @throws {Error} Whatever the tokenizer throws other than its own rejection.
 */
export function portableSource(pattern: string): string | null {
  const chars = Array.from(pattern);
  if (chars.length > MAX_PATTERN_LENGTH || chars.some((char) => isSurrogate(codePoint(char)))) {
    return null;
  }
  const [source, anchored] = simplify(pattern);
  for (const asAnchored of anchored ? [false, true] : [false]) {
    try {
      new Tokenizer(source, asAnchored).run();
      return source;
    } catch (error) {
      if (!(error instanceof RejectedError)) {
        throw error;
      }
    }
  }
  return null;
}

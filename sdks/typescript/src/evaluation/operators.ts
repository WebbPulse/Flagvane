/**
 * Clause operators: each turns a clause's values into a predicate over one attribute value.
 *
 * @packageDocumentation
 */

import { MAX_SUBJECT_LENGTH, portableSource } from './regex.js';
import { EvaluationError, type ErrorCode } from './result.js';

/**
 * A test applied to one attribute value.
 */
export type Predicate = (attribute: unknown) => boolean;

type Scalar = string | boolean | number;
type Ordering = (sign: number) => boolean;
type Builder = (op: string, values: readonly unknown[], code: ErrorCode) => Predicate;
type Identifier = readonly [rank: number, numeric: bigint, text: string];

interface SemVerKey {
  readonly core: readonly [bigint, bigint, bigint];
  readonly release: number;
  readonly identifiers: readonly Identifier[];
}

const SEMVER =
  /^(0|[1-9][0-9]*)(?:\.(0|[1-9][0-9]*))?(?:\.(0|[1-9][0-9]*))?(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$/;
const TIMESTAMP =
  /^([0-9]{4})-([0-9]{2})-([0-9]{2})[Tt ]([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]+))?([Zz]|[+-][0-9]{2}:[0-9]{2})$/;
const DIGITS = /^[0-9]+$/;
const MILLISECONDS_PER_SECOND = 1000;
const SECONDS_PER_MINUTE = 60;
const SECONDS_PER_DAY = 86_400;
const MINUTES_PER_DAY = 1440;
const DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31] as const;

const ORDERINGS: ReadonlyMap<string, Ordering> = new Map<string, Ordering>([
  ['eq', (sign) => sign === 0],
  ['lt', (sign) => sign < 0],
  ['lte', (sign) => sign <= 0],
  ['gt', (sign) => sign > 0],
  ['gte', (sign) => sign >= 0],
  ['before', (sign) => sign < 0],
  ['after', (sign) => sign > 0],
]);

const STRING_TESTS: ReadonlyMap<string, (attribute: string, value: string) => boolean> = new Map([
  ['contains', (attribute: string, value: string) => attribute.includes(value)],
  ['starts_with', (attribute: string, value: string) => attribute.startsWith(value)],
  ['ends_with', (attribute: string, value: string) => attribute.endsWith(value)],
]);

/**
 * Reports whether a value is a finite JSON number; booleans are not numbers.
 *
 * @param value - The candidate value.
 * @returns Whether the value is a finite number.
 */
export function isNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

/**
 * Reports whether a value is a string, boolean or finite number.
 *
 * @param value - The candidate value.
 * @returns Whether `eq` and `in` can compare the value.
 */
function isScalar(value: unknown): value is Scalar {
  return typeof value === 'string' || typeof value === 'boolean' || isNumber(value);
}

/**
 * Compares two numbers or bigints.
 *
 * @param left - The attribute side.
 * @param right - The clause side.
 * @returns -1, 0 or 1 as `left` is less than, equal to or greater than `right`.
 */
function sign<T extends number | bigint | string>(left: T, right: T): number {
  return left > right ? 1 : left < right ? -1 : 0;
}

/**
 * Looks up the ordering test for an operator.
 *
 * @param op - The operator, without any `semver_` prefix.
 * @param code - The error code when the operator has no ordering.
 * @returns The ordering test.
 * @throws {@link EvaluationError} The operator has no ordering.
 */
function ordering(op: string, code: ErrorCode): Ordering {
  const found = ORDERINGS.get(op);
  if (found === undefined) {
    throw new EvaluationError(code);
  }
  return found;
}

/**
 * Builds the predicate for `eq` and `in`; scalars compare strictly, so `true` never equals `1`.
 *
 * @param op - `eq`, which takes exactly one value, or `in`.
 * @param values - The clause values; each must be a string, boolean or finite number.
 * @param code - The error code for malformed values.
 * @returns A predicate true when the attribute equals any value.
 * @throws {@link EvaluationError} The values are malformed.
 */
function buildEquality(op: string, values: readonly unknown[], code: ErrorCode): Predicate {
  const scalars: Scalar[] = [];
  for (const value of values) {
    if (!isScalar(value)) {
      throw new EvaluationError(code);
    }
    scalars.push(value);
  }
  if (op === 'eq' && scalars.length !== 1) {
    throw new EvaluationError(code);
  }
  return (attribute) => scalars.some((value) => attribute === value);
}

/**
 * Requires every clause value to be a string.
 *
 * @param values - The clause values.
 * @param code - The error code for malformed values.
 * @returns The values as strings.
 * @throws {@link EvaluationError} A value is not a string.
 */
function strings(values: readonly unknown[], code: ErrorCode): string[] {
  const result: string[] = [];
  for (const value of values) {
    if (typeof value !== 'string') {
      throw new EvaluationError(code);
    }
    result.push(value);
  }
  return result;
}

/**
 * Builds the predicate for `contains`, `starts_with` and `ends_with`.
 *
 * @param op - The operator.
 * @param values - The clause values; each must be a string.
 * @param code - The error code for malformed values.
 * @returns A predicate true when a string attribute passes the test for any value.
 * @throws {@link EvaluationError} The values are malformed.
 */
function buildStringTest(op: string, values: readonly unknown[], code: ErrorCode): Predicate {
  const operands = strings(values, code);
  const test = STRING_TESTS.get(op);
  if (test === undefined) {
    throw new EvaluationError(code);
  }
  return (attribute) =>
    typeof attribute === 'string' && operands.some((value) => test(attribute, value));
}

/**
 * Builds the error that names a refused `matches` pattern.
 *
 * @param pattern - The pattern as written in the flag.
 * @param code - The error code to report.
 * @returns The error, whose message is the same in every SDK.
 */
function refused(pattern: string, code: ErrorCode): EvaluationError {
  return new EvaluationError(
    code,
    `matches pattern ${JSON.stringify(pattern)} is outside the portable dialect or too slow to search`,
  );
}

/**
 * Compiles a `matches` pattern in the portable dialect, with ASCII shorthands and `.` matching
 * any character.
 *
 * @param pattern - The pattern.
 * @param code - The error code when it is outside the portable dialect.
 * @returns The compiled pattern.
 * @throws {@link EvaluationError} The pattern is outside the portable dialect or does not compile.
 */
function compile(pattern: string, code: ErrorCode): RegExp {
  const source = portableSource(pattern);
  if (source === null) {
    throw refused(pattern, code);
  }
  try {
    return new RegExp(source, 'su');
  } catch {
    throw refused(pattern, code);
  }
}

/**
 * Builds the predicate for `matches`, an unanchored regular expression search.
 *
 * @param _op - The operator.
 * @param values - The clause values; each must be a valid pattern.
 * @param code - The error code for malformed values.
 * @returns A predicate true when a string attribute contains a match for any pattern. It is false
 * for an attribute longer than {@link MAX_SUBJECT_LENGTH} code points, which is never searched.
 * @throws {@link EvaluationError} A pattern is not a string or is outside the portable dialect.
 */
function buildMatches(_op: string, values: readonly unknown[], code: ErrorCode): Predicate {
  const patterns = strings(values, code).map((pattern) => compile(pattern, code));
  return (attribute) =>
    typeof attribute === 'string' &&
    attribute.length <= 2 * MAX_SUBJECT_LENGTH &&
    Array.from(attribute).length <= MAX_SUBJECT_LENGTH &&
    patterns.some((pattern) => pattern.test(attribute));
}

/**
 * Builds the predicate for `lt`, `lte`, `gt` and `gte`.
 *
 * @param op - The operator.
 * @param values - The clause values; each must be a finite number.
 * @param code - The error code for malformed values.
 * @returns A predicate true when a numeric attribute compares as required with any value.
 * @throws {@link EvaluationError} A value is not a finite number.
 */
function buildNumeric(op: string, values: readonly unknown[], code: ErrorCode): Predicate {
  const numbers: number[] = [];
  for (const value of values) {
    if (!isNumber(value)) {
      throw new EvaluationError(code);
    }
    numbers.push(value);
  }
  const test = ordering(op, code);
  return (attribute) =>
    isNumber(attribute) && numbers.some((value) => test(sign(attribute, value)));
}

/**
 * Parses a semantic version into a precedence key; a missing minor or patch reads as zero.
 *
 * @param value - The candidate value.
 * @returns The precedence key, or `null` when the value is not a version string.
 */
export function parseSemver(value: unknown): SemVerKey | null {
  if (typeof value !== 'string') {
    return null;
  }
  const match = SEMVER.exec(value);
  if (match === null) {
    return null;
  }
  const [, major = '0', minor = '0', patch = '0', prerelease] = match;
  const parts = prerelease === undefined ? [] : prerelease.split('.');
  return {
    core: [BigInt(major), BigInt(minor), BigInt(patch)],
    release: parts.length === 0 ? 1 : 0,
    identifiers: parts.map((part): Identifier =>
      DIGITS.test(part) ? [0, BigInt(part), ''] : [1, 0n, part],
    ),
  };
}

/**
 * Compares two version precedence keys per SemVer 2.0; build metadata is already dropped.
 *
 * @param left - The attribute side.
 * @param right - The clause side.
 * @returns -1, 0 or 1 as `left` precedes, equals or follows `right`.
 */
function compareSemver(left: SemVerKey, right: SemVerKey): number {
  for (let index = 0; index < left.core.length; index += 1) {
    const result = sign(left.core[index] ?? 0n, right.core[index] ?? 0n);
    if (result !== 0) {
      return result;
    }
  }
  const release = sign(left.release, right.release);
  if (release !== 0) {
    return release;
  }
  const shared = Math.min(left.identifiers.length, right.identifiers.length);
  for (let index = 0; index < shared; index += 1) {
    const [leftRank, leftNumber, leftText] = left.identifiers[index]!;
    const [rightRank, rightNumber, rightText] = right.identifiers[index]!;
    const result =
      sign(leftRank, rightRank) || sign(leftNumber, rightNumber) || sign(leftText, rightText);
    if (result !== 0) {
      return result;
    }
  }
  return sign(left.identifiers.length, right.identifiers.length);
}

/**
 * Builds the predicate for the `semver_*` operators.
 *
 * @param op - The operator.
 * @param values - The clause values; each must be a semantic version string.
 * @param code - The error code for malformed values.
 * @returns A predicate true when a version attribute compares as required with any value.
 * @throws {@link EvaluationError} A value is not a semantic version.
 */
function buildSemver(op: string, values: readonly unknown[], code: ErrorCode): Predicate {
  const keys: SemVerKey[] = [];
  for (const value of values) {
    const key = parseSemver(value);
    if (key === null) {
      throw new EvaluationError(code);
    }
    keys.push(key);
  }
  const test = ordering(op.slice('semver_'.length), code);
  return (attribute) => {
    const key = parseSemver(attribute);
    return key !== null && keys.some((other) => test(compareSemver(key, other)));
  };
}

/**
 * Reports whether a proleptic Gregorian year is a leap year.
 *
 * @param year - The year.
 * @returns Whether February has 29 days.
 */
function isLeapYear(year: number): boolean {
  return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
}

/**
 * Counts days from 1970-01-01 to a proleptic Gregorian date, valid for any year.
 *
 * @param year - The year.
 * @param month - The month, 1 to 12.
 * @param day - The day of the month.
 * @returns The day number, negative before the epoch.
 */
function daysFromCivil(year: number, month: number, day: number): number {
  const shifted = month <= 2 ? year - 1 : year;
  const era = Math.floor(shifted / 400);
  const yearOfEra = shifted - era * 400;
  const dayOfYear = Math.floor((153 * (month + (month > 2 ? -3 : 9)) + 2) / 5) + day - 1;
  const dayOfEra =
    yearOfEra * 365 + Math.floor(yearOfEra / 4) - Math.floor(yearOfEra / 100) + dayOfYear;
  return era * 146_097 + dayOfEra - 719_468;
}

/**
 * Converts an RFC 3339 offset to minutes east of UTC.
 *
 * @param text - `Z`, `z`, `+HH:MM` or `-HH:MM`.
 * @returns The offset in minutes, or `null` when it is a whole day or more, as Python rejects.
 */
function offsetMinutes(text: string): number | null {
  if (text === 'Z' || text === 'z') {
    return 0;
  }
  const minutes =
    Number.parseInt(text.slice(1, 3), 10) * SECONDS_PER_MINUTE +
    Number.parseInt(text.slice(4, 6), 10);
  if (minutes >= MINUTES_PER_DAY) {
    return null;
  }
  return text.startsWith('-') ? -minutes : minutes;
}

/**
 * Parses a point in time as milliseconds since the Unix epoch.
 *
 * @param value - An RFC 3339 timestamp with an offset, or a number of epoch milliseconds.
 * @returns Milliseconds since the epoch, or `null` when the value is not a point in time.
 */
export function parseInstant(value: unknown): number | null {
  if (isNumber(value)) {
    return value;
  }
  if (typeof value !== 'string') {
    return null;
  }
  const match = TIMESTAMP.exec(value);
  if (match === null) {
    return null;
  }
  const [, yearText, monthText, dayText, hourText, minuteText, secondText, fraction, offsetText] =
    match;
  const [year, month, day, hour, minute, second] = [
    yearText,
    monthText,
    dayText,
    hourText,
    minuteText,
    secondText,
  ].map((part) => Number.parseInt(part ?? '', 10));
  if (
    year === undefined ||
    month === undefined ||
    day === undefined ||
    hour === undefined ||
    minute === undefined ||
    second === undefined ||
    offsetText === undefined
  ) {
    return null;
  }
  const monthDays = DAYS_IN_MONTH[month - 1];
  if (year < 1 || monthDays === undefined || hour > 23 || minute > 59 || second > 59) {
    return null;
  }
  const lastDay = month === 2 && isLeapYear(year) ? 29 : monthDays;
  const offset = offsetMinutes(offsetText);
  if (day < 1 || day > lastDay || offset === null) {
    return null;
  }
  const seconds =
    daysFromCivil(year, month, day) * SECONDS_PER_DAY +
    hour * 3600 +
    minute * SECONDS_PER_MINUTE +
    second -
    offset * SECONDS_PER_MINUTE;
  const fractionMs =
    fraction === undefined ? 0 : Number.parseFloat(`0.${fraction}`) * MILLISECONDS_PER_SECOND;
  return seconds * MILLISECONDS_PER_SECOND + fractionMs;
}

/**
 * Builds the predicate for `before` and `after`.
 *
 * @param op - The operator.
 * @param values - The clause values; each must be an RFC 3339 timestamp or epoch milliseconds.
 * @param code - The error code for malformed values.
 * @returns A predicate true when a time attribute is strictly before or after any value.
 * @throws {@link EvaluationError} A value is not a point in time.
 */
function buildTemporal(op: string, values: readonly unknown[], code: ErrorCode): Predicate {
  const instants: number[] = [];
  for (const value of values) {
    const instant = parseInstant(value);
    if (instant === null) {
      throw new EvaluationError(code);
    }
    instants.push(instant);
  }
  const test = ordering(op, code);
  return (attribute) => {
    const instant = parseInstant(attribute);
    return instant !== null && instants.some((other) => test(sign(instant, other)));
  };
}

const BUILDERS: ReadonlyMap<string, Builder> = new Map<string, Builder>([
  ['eq', buildEquality],
  ['in', buildEquality],
  ['contains', buildStringTest],
  ['starts_with', buildStringTest],
  ['ends_with', buildStringTest],
  ['matches', buildMatches],
  ['lt', buildNumeric],
  ['lte', buildNumeric],
  ['gt', buildNumeric],
  ['gte', buildNumeric],
  ['semver_eq', buildSemver],
  ['semver_lt', buildSemver],
  ['semver_lte', buildSemver],
  ['semver_gt', buildSemver],
  ['semver_gte', buildSemver],
  ['before', buildTemporal],
  ['after', buildTemporal],
]);

/**
 * Turns an attribute operator and its values into a predicate over one attribute value.
 *
 * @param op - The operator; `segment_match` is not an attribute operator.
 * @param values - The clause values.
 * @param code - The error code to throw when the operator or values are malformed.
 * @returns A predicate over a single, non-list attribute value.
 * @throws {@link EvaluationError} The operator is unknown or the values are malformed.
 */
export function buildPredicate(op: string, values: readonly unknown[], code: ErrorCode): Predicate {
  const builder = BUILDERS.get(op);
  if (builder === undefined) {
    throw new EvaluationError(code);
  }
  return builder(op, values, code);
}

/**
 * Runs the engine against every shared conformance fixture in `spec/conformance`.
 */

import { readdirSync, readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

import { valueDigest } from './hashing.js';
import { bucket, evaluate } from './index.js';

const FIXTURES = new URL('../../../../spec/conformance/', import.meta.url);
const SCHEMA_FILE = 'schema.json';
const RESULT_DEFAULTS = { rule_id: null, error_code: null, prerequisite_key: null };

interface Case {
  readonly name: string;
  readonly flag: unknown;
  readonly context: unknown;
  readonly segments: unknown;
  readonly flags: unknown;
  readonly hashSalt: string | null;
  readonly expected: Readonly<Record<string, unknown>>;
}

interface BucketCase {
  readonly flag_key: string;
  readonly salt: string;
  readonly bucket_by_value: string;
  readonly bucket: number;
}

interface DigestCase {
  readonly salt: string;
  readonly value: string | number | boolean;
  readonly digest: string;
}

type PatternOutcome = 'refused' | 'found' | 'absent';

interface PatternCase {
  readonly pattern: string;
  readonly subject: string;
  readonly outcome: PatternOutcome;
}

interface FixtureFile {
  readonly stem: string;
  readonly cases: readonly Case[];
  readonly buckets: readonly BucketCase[];
  readonly digests: readonly DigestCase[];
  readonly patterns: readonly PatternCase[];
}

/**
 * Reports whether a value is a JSON object.
 *
 * @param value - The candidate value.
 * @returns Whether the value is a non-null, non-array object.
 */
function isRecord(value: unknown): value is Readonly<Record<string, unknown>> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * Reads an optional list field of a fixture file.
 *
 * @param data - The fixture file.
 * @param name - The field name.
 * @returns The list, empty when absent.
 * @throws Error when the field is present but not a list.
 */
function listField(data: Readonly<Record<string, unknown>>, name: string): readonly unknown[] {
  const value = data[name];
  if (value === undefined) {
    return [];
  }
  if (!Array.isArray(value)) {
    throw new Error(`Fixture field ${name} is not a list.`);
  }
  return value;
}

/**
 * Narrows one evaluation case; absent segments and flags default to empty mappings.
 *
 * @param value - The raw case.
 * @returns The case.
 * @throws Error when the case lacks a name or an expected object.
 */
function toCase(value: unknown): Case {
  if (!isRecord(value) || typeof value['name'] !== 'string' || !isRecord(value['expected'])) {
    throw new Error(`Malformed fixture case: ${JSON.stringify(value)}`);
  }
  return {
    name: value['name'],
    flag: value['flag'],
    context: value['context'],
    segments: 'segments' in value ? value['segments'] : {},
    flags: 'flags' in value ? value['flags'] : {},
    hashSalt: typeof value['hash_salt'] === 'string' ? value['hash_salt'] : null,
    expected: value['expected'],
  };
}

/**
 * Narrows one bucketing golden value.
 *
 * @param value - The raw golden value.
 * @returns The golden value.
 * @throws Error when a field has the wrong type.
 */
function toBucketCase(value: unknown): BucketCase {
  if (
    isRecord(value) &&
    typeof value['flag_key'] === 'string' &&
    typeof value['salt'] === 'string' &&
    typeof value['bucket_by_value'] === 'string' &&
    typeof value['bucket'] === 'number'
  ) {
    return {
      flag_key: value['flag_key'],
      salt: value['salt'],
      bucket_by_value: value['bucket_by_value'],
      bucket: value['bucket'],
    };
  }
  throw new Error(`Malformed bucketing fixture: ${JSON.stringify(value)}`);
}

/**
 * Narrows one value digest golden value.
 *
 * @param value - The raw golden value.
 * @returns The golden value.
 * @throws Error when a field has the wrong type.
 */
function toDigestCase(value: unknown): DigestCase {
  if (
    isRecord(value) &&
    typeof value['salt'] === 'string' &&
    typeof value['digest'] === 'string' &&
    (typeof value['value'] === 'string' ||
      typeof value['value'] === 'number' ||
      typeof value['value'] === 'boolean')
  ) {
    return { salt: value['salt'], value: value['value'], digest: value['digest'] };
  }
  throw new Error(`Malformed digest fixture: ${JSON.stringify(value)}`);
}

/**
 * Narrows one `matches` pattern outcome.
 *
 * @param value - The raw pattern outcome.
 * @returns The pattern outcome.
 * @throws Error when a field has the wrong type.
 */
function toPatternCase(value: unknown): PatternCase {
  if (
    isRecord(value) &&
    typeof value['pattern'] === 'string' &&
    typeof value['subject'] === 'string' &&
    (value['outcome'] === 'refused' ||
      value['outcome'] === 'found' ||
      value['outcome'] === 'absent')
  ) {
    return { pattern: value['pattern'], subject: value['subject'], outcome: value['outcome'] };
  }
  throw new Error(`Malformed pattern fixture: ${JSON.stringify(value)}`);
}

/**
 * Loads every fixture file except the schema.
 *
 * @returns The fixture files in name order.
 * @throws Error when a file is not a JSON object.
 */
function loadFixtures(): FixtureFile[] {
  return readdirSync(FIXTURES)
    .filter((name) => name.endsWith('.json') && name !== SCHEMA_FILE)
    .sort()
    .map((name) => {
      const data: unknown = JSON.parse(readFileSync(new URL(name, FIXTURES), 'utf8'));
      if (!isRecord(data)) {
        throw new Error(`${name} is not a JSON object.`);
      }
      return {
        stem: name.replace(/\.json$/, ''),
        cases: listField(data, 'cases').map(toCase),
        buckets: listField(data, 'buckets').map(toBucketCase),
        digests: listField(data, 'digests').map(toDigestCase),
        patterns: listField(data, 'patterns').map(toPatternCase),
      };
    });
}

const FILES = loadFixtures();
const BUCKETS = FILES.flatMap((file) => file.buckets);
const DIGESTS = FILES.flatMap((file) => file.digests);
const PATTERNS = FILES.flatMap((file) => file.patterns);
const PATTERN_RESULTS: Readonly<Record<PatternOutcome, Readonly<Record<string, unknown>>>> = {
  refused: { value: null, reason: 'ERROR', error_code: 'MALFORMED_FLAG' },
  found: { value: true, reason: 'TARGETING_MATCH', error_code: null },
  absent: { value: false, reason: 'DEFAULT', error_code: null },
};

describe('conformance fixtures', () => {
  it('are present, non-empty and uniquely named per file', () => {
    expect(FILES.length).toBeGreaterThan(0);
    for (const file of FILES) {
      const names = file.cases.map((entry) => entry.name);
      expect(names.length + file.buckets.length + file.patterns.length, file.stem).toBeGreaterThan(
        0,
      );
      expect(new Set(names).size, file.stem).toBe(names.length);
    }
    expect(BUCKETS.length).toBeGreaterThanOrEqual(50);
  });
});

describe.each(FILES.filter((file) => file.cases.length > 0))('$stem', ({ cases }) => {
  it.each(cases)('$name', (entry) => {
    const result = evaluate(entry.flag, entry.context, entry.segments, entry.flags, entry.hashSalt);
    const { error_message: _message, ...actual } = result;
    expect(actual).toStrictEqual({ ...RESULT_DEFAULTS, ...entry.expected });
  });
});

describe('bucketing golden values', () => {
  it.each(BUCKETS)('$flag_key.$salt.$bucket_by_value', (entry) => {
    expect(bucket(entry.flag_key, entry.salt, entry.bucket_by_value)).toBe(entry.bucket);
  });
});

describe('value digest golden values', () => {
  it('are present', () => {
    expect(DIGESTS.length).toBeGreaterThan(0);
  });

  it.each(DIGESTS)('$salt.$value', (entry) => {
    expect(valueDigest(entry.salt, entry.value)).toBe(entry.digest);
  });
});

describe('matches pattern outcomes', () => {
  it('cover refused and working patterns', () => {
    expect(new Set(PATTERNS.map((entry) => entry.outcome))).toEqual(
      new Set(Object.keys(PATTERN_RESULTS)),
    );
  });

  it.each(PATTERNS)('$pattern is $outcome', ({ pattern, subject, outcome }) => {
    const flag = {
      key: 'flag',
      on: true,
      salt: 'salt',
      variations: [false, true],
      off_variation: 0,
      fallthrough: { variation: 0 },
      rules: [
        {
          id: 'rule',
          clauses: [{ attribute: 'attr', op: 'matches', values: [pattern] }],
          variation: 1,
        },
      ],
    };
    const context = { kind: 'user', targetingKey: 'user-1', attributes: { attr: subject } };
    const result = evaluate(flag, context, {}, {});
    expect(result).toMatchObject(PATTERN_RESULTS[outcome]);
    expect(result.error_message).toBe(
      outcome === 'refused'
        ? `matches pattern ${JSON.stringify(pattern)} is outside the portable dialect or too slow to search`
        : undefined,
    );
  });
});

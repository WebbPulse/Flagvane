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

interface FixtureFile {
  readonly stem: string;
  readonly cases: readonly Case[];
  readonly buckets: readonly BucketCase[];
  readonly digests: readonly DigestCase[];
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
      };
    });
}

const FILES = loadFixtures();
const BUCKETS = FILES.flatMap((file) => file.buckets);
const DIGESTS = FILES.flatMap((file) => file.digests);

describe('conformance fixtures', () => {
  it('are present, non-empty and uniquely named per file', () => {
    expect(FILES.length).toBeGreaterThan(0);
    for (const file of FILES) {
      const names = file.cases.map((entry) => entry.name);
      expect(names.length + file.buckets.length, file.stem).toBeGreaterThan(0);
      expect(new Set(names).size, file.stem).toBe(names.length);
    }
    expect(BUCKETS.length).toBeGreaterThanOrEqual(50);
  });
});

describe.each(FILES.filter((file) => file.cases.length > 0))('$stem', ({ cases }) => {
  it.each(cases)('$name', (entry) => {
    const result = evaluate(entry.flag, entry.context, entry.segments, entry.flags, entry.hashSalt);
    expect(result).toStrictEqual({ ...RESULT_DEFAULTS, ...entry.expected });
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

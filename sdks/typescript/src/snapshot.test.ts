/**
 * Tests for parsing the config snapshot against `spec/snapshot`.
 */

import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

import { parseSnapshot, SnapshotError } from './index.js';

const EXAMPLES = new URL('../../../spec/snapshot/examples/', import.meta.url);

/**
 * Reads one of the shared snapshot examples.
 *
 * @param name - The example's file name without extension.
 * @returns The document text.
 */
function example(name: string): string {
  return readFileSync(new URL(`${name}.json`, EXAMPLES), 'utf8');
}

/**
 * Serialises an envelope around the given members.
 *
 * @param overrides - Members replacing or extending a valid empty snapshot.
 * @returns The document text.
 */
function envelope(overrides: Record<string, unknown>): string {
  return JSON.stringify({
    schema_version: 1,
    version: 3,
    project: 'web',
    environment: 'production',
    flags: {},
    segments: {},
    ...overrides,
  });
}

describe('parseSnapshot', () => {
  it('parses the server-key example', () => {
    const snapshot = parseSnapshot(example('server'));
    expect(snapshot.version).toBe(42);
    expect(snapshot.project).toBe('web');
    expect(snapshot.environment).toBe('production');
    expect(Object.keys(snapshot.flags)).toContain('internal-tools');
    expect(snapshot.segments['beta']).toMatchObject({ included: ['user-in'] });
  });

  it('parses the client-key example', () => {
    const snapshot = parseSnapshot(example('client'));
    expect(Object.keys(snapshot.flags)).not.toContain('internal-tools');
    expect(snapshot.segments['beta']).not.toHaveProperty('included');
    expect(snapshot.hashSalt).toMatch(/^[0-9a-f]{64}$/);
    expect(example('client')).not.toContain('"user-vip"');
    expect(example('client')).not.toContain('"pro"');
  });

  it('reads no hash salt from a schema version 1 snapshot', () => {
    expect(parseSnapshot(example('server')).hashSalt).toBeNull();
    expect(parseSnapshot(envelope({ hash_salt: 'ignored' })).hashSalt).toBeNull();
  });

  it('parses the empty example', () => {
    const snapshot = parseSnapshot(example('empty'));
    expect(snapshot.version).toBe(0);
    expect(snapshot.flags).toEqual({});
    expect(snapshot.segments).toEqual({});
  });

  it('keeps a member named like an object prototype property as an own member', () => {
    const snapshot = parseSnapshot(
      envelope({ flags: { ['__proto__']: { key: '__proto__', on: true } } }),
    );
    expect(Object.hasOwn(snapshot.flags, '__proto__')).toBe(true);
  });

  it.each([
    ['not JSON', '{', 'snapshot is not valid JSON'],
    ['an array', '[]', 'snapshot must be a JSON object'],
    ['null', 'null', 'snapshot must be a JSON object'],
    [
      'an unknown schema version',
      envelope({ schema_version: 3 }),
      'unsupported schema_version 3; this SDK reads 1 to 2',
    ],
    [
      'schema version 0',
      envelope({ schema_version: 0 }),
      'unsupported schema_version 0; this SDK reads 1 to 2',
    ],
    [
      'schema version 2 without a hash salt',
      envelope({ schema_version: 2 }),
      'hash_salt must be a non-empty string',
    ],
    [
      'a missing schema version',
      envelope({ schema_version: undefined }),
      'schema_version must be a non-negative integer',
    ],
    ['a negative version', envelope({ version: -1 }), 'version must be a non-negative integer'],
    ['a fractional version', envelope({ version: 1.5 }), 'version must be a non-negative integer'],
    ['a string version', envelope({ version: '3' }), 'version must be a non-negative integer'],
    ['an empty project', envelope({ project: '' }), 'project must be a non-empty string'],
    [
      'a missing environment',
      envelope({ environment: undefined }),
      'environment must be a non-empty string',
    ],
    ['flags as a list', envelope({ flags: [] }), 'flags must be a JSON object'],
    ['missing segments', envelope({ segments: undefined }), 'segments must be a JSON object'],
    [
      'a flag that is not an object',
      envelope({ flags: { a: 1 } }),
      'flags.a must be a JSON object',
    ],
    [
      'a flag key that disagrees with its name',
      envelope({ flags: { a: { key: 'b' } } }),
      'flags.a.key must equal its member name',
    ],
    [
      'a segment key that disagrees with its name',
      envelope({ segments: { a: { key: 'b' } } }),
      'segments.a.key must equal its member name',
    ],
  ])('rejects %s', (_name, body, message) => {
    expect(() => parseSnapshot(body)).toThrow(new SnapshotError(message));
  });

  it('leaves validating each flag to the engine', () => {
    const snapshot = parseSnapshot(envelope({ flags: { broken: { key: 'broken' } } }));
    expect(snapshot.flags['broken']).toEqual({ key: 'broken' });
  });
});

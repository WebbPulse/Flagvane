/**
 * Tests of client snapshot value digests and the SHA-256 they are built on.
 */

import { createHash, createHmac } from 'node:crypto';

import { describe, expect, it } from 'vitest';

import { isDigest, valueDigest } from './hashing.js';
import { hmacSha256, sha256, toHex } from './sha256.js';
import { utf8Encode } from './sha1.js';

const SALT = 'salt';

describe('sha256', () => {
  it.each(['', 'abc', 'a'.repeat(55), 'a'.repeat(56), 'a'.repeat(64), 'zoë 例え 😀'.repeat(20)])(
    'matches node for %#',
    (text) => {
      expect(toHex(sha256(utf8Encode(text)))).toBe(createHash('sha256').update(text).digest('hex'));
    },
  );

  it.each([
    ['key', 'message'],
    ['', ''],
    ['k'.repeat(64), 'm'],
    ['k'.repeat(65), 'long key'],
  ])('computes HMAC as node does for a %s key', (key, message) => {
    expect(toHex(hmacSha256(utf8Encode(key), utf8Encode(message)))).toBe(
      createHmac('sha256', key).update(message).digest('hex'),
    );
  });
});

describe('valueDigest', () => {
  it('gives equal numbers one digest', () => {
    expect(valueDigest(SALT, 1)).toBe(valueDigest(SALT, 1.0));
    expect(valueDigest(SALT, -0)).toBe(valueDigest(SALT, 0));
  });

  it('keeps types apart', () => {
    const digests = new Set([
      valueDigest(SALT, '1'),
      valueDigest(SALT, 1),
      valueDigest(SALT, true),
    ]);
    expect(digests.size).toBe(3);
  });

  it.each([null, undefined, [1], { a: 1 }, Number.NaN, Number.POSITIVE_INFINITY])(
    'has no digest for %s',
    (value) => {
      expect(valueDigest(SALT, value)).toBeNull();
    },
  );

  it('digests a lone surrogate as the replacement character', () => {
    expect(valueDigest(SALT, '\ud800')).toBe(valueDigest(SALT, '\ufffd'));
  });

  it('is keyed by the salt', () => {
    expect(valueDigest(SALT, 'user')).not.toBe(valueDigest('other', 'user'));
  });
});

describe('isDigest', () => {
  it('accepts only 64 lowercase hex digits', () => {
    const digest = valueDigest(SALT, 'x') ?? '';
    expect(isDigest(digest)).toBe(true);
    expect(isDigest(digest.toUpperCase())).toBe(false);
    expect(isDigest(digest.slice(1))).toBe(false);
    expect(isDigest(1)).toBe(false);
  });
});

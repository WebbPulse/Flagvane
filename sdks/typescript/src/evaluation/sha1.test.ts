/**
 * Tests for the internal synchronous SHA-1 against standard vectors and Node's implementation.
 */

import { createHash } from 'node:crypto';

import { describe, expect, it } from 'vitest';

import { sha1Hex, utf8Encode } from './sha1.js';

describe('sha1Hex', () => {
  it.each([
    ['', 'da39a3ee5e6b4b0d3255bfef95601890afd80709'],
    ['abc', 'a9993e364706816aba3e25717850c26c9cd0d89d'],
    [
      'abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq',
      '84983e441c3bd26ebaae4aa1f95129e5e54670f1',
    ],
    ['a'.repeat(1_000_000), '34aa973cd4c4daa4f61eeb2bdbad27316534016f'],
  ])('hashes the standard vector of length %#', (input, digest) => {
    expect(sha1Hex(input)).toBe(digest);
  });

  it('agrees with node:crypto across block boundaries and multi-byte characters', () => {
    const alphabet = ['a', 'Z', '0', '.', 'é', 'ü', '日', '本', '🚀', '\u0000'];
    for (let length = 0; length < 200; length += 1) {
      const text = Array.from(
        { length },
        (_, index) => alphabet[(index * 7 + length) % alphabet.length],
      ).join('');
      expect(sha1Hex(text)).toBe(createHash('sha1').update(text, 'utf8').digest('hex'));
    }
  });
});

describe('utf8Encode', () => {
  it('matches Buffer for one to four byte characters', () => {
    const text = 'aé日🚀';
    expect(utf8Encode(text)).toEqual([...Buffer.from(text, 'utf8')]);
  });

  it('replaces a lone surrogate with U+FFFD as TextEncoder does', () => {
    expect(utf8Encode('a\ud800b')).toEqual([...new TextEncoder().encode('a\ud800b')]);
  });
});

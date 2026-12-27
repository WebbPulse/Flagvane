/**
 * Client snapshot value digests.
 *
 * A client-key snapshot (schema version 2) lists targeted keys and the values of `eq` and `in`
 * clauses as digests, so the browser never receives them. A digest is the lowercase hex
 * HMAC-SHA256, keyed by the UTF-8 snapshot `hash_salt`, of the value's type-tagged encoding:
 * `s:` and the string, `b:true` or `b:false`, or `n:` and the 16 hex digits of the number's
 * IEEE 754 binary64 bits with negative zero as zero. The tags keep types apart and numbers
 * compare by value, exactly as the engine's equality does.
 *
 * @packageDocumentation
 */

import { hmacSha256, toHex } from './sha256.js';
import { utf8Encode } from './sha1.js';

const DIGEST_PATTERN = /^[0-9a-f]{64}$/;

/**
 * Encodes a value with its type tag, or returns `null` for a value equality never matches.
 *
 * @param value - The value.
 * @returns The tagged text, or `null` for anything but a string, boolean or finite number.
 */
function tagged(value: unknown): string | null {
  if (typeof value === 'string') {
    return `s:${value}`;
  }
  if (typeof value === 'boolean') {
    return `b:${String(value)}`;
  }
  if (typeof value === 'number' && Number.isFinite(value)) {
    const view = new DataView(new ArrayBuffer(8));
    view.setFloat64(0, value + 0);
    const high = view.getUint32(0).toString(16).padStart(8, '0');
    const low = view.getUint32(4).toString(16).padStart(8, '0');
    return `n:${high}${low}`;
  }
  return null;
}

/**
 * Digests one targeting value under a snapshot's salt.
 *
 * @param salt - The snapshot's `hash_salt`.
 * @param value - The value.
 * @returns The digest, or `null` when the value cannot be hashed.
 */
export function valueDigest(salt: string, value: unknown): string | null {
  const text = tagged(value);
  if (text === null) {
    return null;
  }
  return toHex(hmacSha256(utf8Encode(salt), utf8Encode(text)));
}

/**
 * Reports whether a value is a well-formed digest.
 *
 * @param value - The candidate.
 * @returns Whether it is 64 lowercase hex digits.
 */
export function isDigest(value: unknown): value is string {
  return typeof value === 'string' && DIGEST_PATTERN.test(value);
}

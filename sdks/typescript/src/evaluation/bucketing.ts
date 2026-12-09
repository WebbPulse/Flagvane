/**
 * Deterministic percentage bucketing shared by every Flagvane implementation.
 *
 * @packageDocumentation
 */

import { sha1Hex } from './sha1.js';

/**
 * The number of buckets a context can land in; rollout weights sum to this.
 */
export const BUCKET_COUNT = 100_000;

const HEX_DIGITS = 15;
const HEX_RADIX = 16;

/**
 * Assigns a context to one of 100000 buckets.
 *
 * The bucket is the first 15 hex digits of `sha1("{flagKey}.{salt}.{bucketByValue}")` read as
 * an integer, modulo 100000. Those 60 bits exceed `Number.MAX_SAFE_INTEGER`, so the remainder is
 * accumulated digit by digit, which keeps every intermediate value exact.
 *
 * @param flagKey - The flag's key.
 * @param salt - The flag's salt in this environment.
 * @param bucketByValue - The context value being bucketed, such as its targeting key.
 * @returns A bucket from 0 to 99999 inclusive.
 */
export function bucket(flagKey: string, salt: string, bucketByValue: string): number {
  const digest = sha1Hex(`${flagKey}.${salt}.${bucketByValue}`);
  let remainder = 0;
  for (const digit of digest.slice(0, HEX_DIGITS)) {
    remainder = (remainder * HEX_RADIX + Number.parseInt(digit, HEX_RADIX)) % BUCKET_COUNT;
  }
  return remainder;
}

/**
 * Tests for reading the signed-in user's id from their access token.
 */

import { describe, expect, it } from 'vitest';

import { readCallerId } from './caller';

/**
 * Builds an unsigned token over a payload, base64url encoded as JWTs are.
 *
 * @param payload - The payload text.
 * @returns The token.
 */
function tokenOver(payload: string): string {
  const binary = String.fromCharCode(...new TextEncoder().encode(payload));
  const encoded = btoa(binary).replaceAll('+', '-').replaceAll('/', '_').replaceAll('=', '');
  return `header.${encoded}.signature`;
}

describe('readCallerId', () => {
  it('reads the subject', () => {
    expect(readCallerId(tokenOver('{"sub":"user-1"}'))).toBe('user-1');
  });

  it('reads a payload whose encoding uses the URL-safe alphabet', () => {
    expect(readCallerId(tokenOver('{"sub":"zoë~~~???","name":"ÿÿÿ"}'))).toBe('zoë~~~???');
  });

  it.each([
    ['no token', null],
    ['an opaque token', 'opaque'],
    ['a payload that is not base64', 'header.%%%.signature'],
    ['a payload that is not JSON', tokenOver('nope')],
    ['a payload without a subject', tokenOver('{}')],
    ['an empty subject', tokenOver('{"sub":""}')],
  ])('answers null for %s', (_case, token) => {
    expect(readCallerId(token)).toBeNull();
  });
});

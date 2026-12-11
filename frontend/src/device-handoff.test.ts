/**
 * Tests for reading the device approval hand-off off a sign-in URL.
 */

import { describe, expect, it } from 'vitest';

import { DEVICE_APPROVAL_PATH, deviceHandOff } from './device-handoff';

const IDENTITY_ORIGIN = 'https://api.flagvane.test';
const CONSOLE_ORIGIN = 'https://app.flagvane.test';
const APPROVAL_URL = `${IDENTITY_ORIGIN}${DEVICE_APPROVAL_PATH}?user_code=WDJB-MJHT`;

/**
 * Builds a sign-in query string carrying a `returnTo`.
 *
 * @param returnTo - The return destination.
 * @param prompt - The `prompt` value, when one is sent.
 * @returns The query string with its leading `?`.
 */
function signInSearch(returnTo: string, prompt?: string): string {
  const params = new URLSearchParams({ returnTo });
  if (prompt !== undefined) {
    params.set('prompt', prompt);
  }
  return `?${params.toString()}`;
}

describe('deviceHandOff', () => {
  it('accepts the approval page on the identity origin with its query', () => {
    expect(deviceHandOff(signInSearch(APPROVAL_URL), IDENTITY_ORIGIN, CONSOLE_ORIGIN)).toEqual({
      returnTo: APPROVAL_URL,
      reauthenticate: false,
    });
  });

  it('asks for a fresh sign-in when prompt=login is sent', () => {
    expect(
      deviceHandOff(signInSearch(APPROVAL_URL, 'login'), IDENTITY_ORIGIN, CONSOLE_ORIGIN),
    ).toEqual({ returnTo: APPROVAL_URL, reauthenticate: true });
  });

  it('ignores a prompt value other than login', () => {
    expect(
      deviceHandOff(signInSearch(APPROVAL_URL, 'consent'), IDENTITY_ORIGIN, CONSOLE_ORIGIN),
    ).toEqual({ returnTo: APPROVAL_URL, reauthenticate: false });
  });

  it('accepts the approval page on the console origin when identity shares it', () => {
    const sameOrigin = `${CONSOLE_ORIGIN}${DEVICE_APPROVAL_PATH}?user_code=WDJB-MJHT`;

    expect(deviceHandOff(signInSearch(sameOrigin), '', CONSOLE_ORIGIN)?.returnTo).toBe(sameOrigin);
  });

  it('answers null when no returnTo is sent', () => {
    expect(deviceHandOff('?prompt=login', IDENTITY_ORIGIN, CONSOLE_ORIGIN)).toBeNull();
  });

  it.each([
    ['another site', `https://evil.test${DEVICE_APPROVAL_PATH}?user_code=WDJB-MJHT`],
    ['a lookalike host', `https://api.flagvane.test.evil.test${DEVICE_APPROVAL_PATH}`],
    ['a protocol relative URL', `//evil.test${DEVICE_APPROVAL_PATH}`],
    ['a plain http downgrade', `http://api.flagvane.test${DEVICE_APPROVAL_PATH}`],
    ['another port', `https://api.flagvane.test:8443${DEVICE_APPROVAL_PATH}`],
    ['the console origin', `${CONSOLE_ORIGIN}${DEVICE_APPROVAL_PATH}`],
    ['another identity path', `${IDENTITY_ORIGIN}/api/auth/authorize`],
    ['a path under the approval page', `${IDENTITY_ORIGIN}${DEVICE_APPROVAL_PATH}/approve`],
    ['a path extending the approval page', `${IDENTITY_ORIGIN}${DEVICE_APPROVAL_PATH}x`],
    ['a dot segment escape', `${IDENTITY_ORIGIN}${DEVICE_APPROVAL_PATH}/../../v1/orgs`],
    ['embedded credentials', `https://user:pass@api.flagvane.test${DEVICE_APPROVAL_PATH}`],
    ['a fragment', `${APPROVAL_URL}#steal`],
    ['a root relative path', DEVICE_APPROVAL_PATH],
    ['a javascript URL', 'javascript:alert(1)'],
    ['a data URL', 'data:text/html,<script>alert(1)</script>'],
    ['garbage', 'not a url'],
  ])('rejects %s', (_label, returnTo) => {
    expect(
      deviceHandOff(signInSearch(returnTo, 'login'), IDENTITY_ORIGIN, CONSOLE_ORIGIN),
    ).toBeNull();
  });
});

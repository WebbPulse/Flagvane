/**
 * Tests for the page a verification email links to.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { FakeFlagvaneApi } from '../testing/fake-api';
import {
  FAKE_INVALID_LINK_MESSAGE,
  FAKE_VERIFICATION_TOKEN,
  FakeIdentity,
} from '../testing/fake-auth';
import { renderConsole } from '../testing/render';
import { EMAIL_VERIFIED } from './SignInPage';
import { LINK_MISSING_TOKEN, VERIFICATION_FAILED } from './VerifyEmailPage';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

/**
 * The verification link for a token, as the identity routes mail it.
 *
 * @param token - The link's token.
 * @returns The console path.
 */
function verifyLink(token: string): string {
  return `/verify-email?${new URLSearchParams({ token }).toString()}`;
}

describe('VerifyEmailPage', () => {
  it('verifies the address and sends the visitor to sign-in', async () => {
    const identity = new FakeIdentity(false);
    renderConsole(new FakeFlagvaneApi(), verifyLink(FAKE_VERIFICATION_TOKEN), identity);

    expect(await screen.findByText(EMAIL_VERIFIED)).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Sign in' })).toBeTruthy();
    expect(identity.verificationSpent).toBe(true);
    expect(identity.verificationAttempts).toBe(1);
  });

  it('shows the refusal for a spent or unknown link and links on', async () => {
    const identity = new FakeIdentity(false);
    identity.verificationSpent = true;
    renderConsole(new FakeFlagvaneApi(), verifyLink(FAKE_VERIFICATION_TOKEN), identity);

    expect(await screen.findByText(FAKE_INVALID_LINK_MESSAGE)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Go to sign in' }).getAttribute('href')).toBe('/login');
    expect(screen.getByRole('link', { name: 'register' }).getAttribute('href')).toBe('/register');
  });

  it('says the token is missing without calling the identity routes', async () => {
    const identity = new FakeIdentity(false);
    renderConsole(new FakeFlagvaneApi(), '/verify-email', identity);

    expect(await screen.findByText(LINK_MISSING_TOKEN)).toBeTruthy();
    expect(identity.verificationAttempts).toBe(0);
  });

  it('says verification failed when the request never arrives', async () => {
    const identity = new FakeIdentity(false);
    identity.verificationUnreachable = true;
    renderConsole(new FakeFlagvaneApi(), verifyLink(FAKE_VERIFICATION_TOKEN), identity);

    expect(await screen.findByText(VERIFICATION_FAILED)).toBeTruthy();
  });

  it('verifies for a visitor who already holds a session', async () => {
    const identity = new FakeIdentity(true);
    renderConsole(new FakeFlagvaneApi(), verifyLink(FAKE_VERIFICATION_TOKEN), identity);

    expect(await screen.findByRole('heading', { name: 'Choose an organization' })).toBeTruthy();
    expect(identity.verificationSpent).toBe(true);
  });
});

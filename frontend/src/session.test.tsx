/**
 * Tests for the console's session: a browser whose session moves to another
 * account, and tokens whose account cannot be read.
 */

import { AccountChangedError, createApiClient } from '@webbpulse/api-client';
import { clearPolledQueryCache, prefetchPolledQuery } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { createFlagvaneApi } from './api/flagvane';
import { INVITE_TOKEN_KEY } from './pages/accept-invite/invite-token';
import { ACCOUNT_UNKNOWN } from './session';
import { FakeFlagvaneApi, fakeProject } from './testing/fake-api';
import { FAKE_API_BASE_URL, FAKE_EMAIL, FAKE_PASSWORD, FakeIdentity } from './testing/fake-auth';
import { renderConsole } from './testing/render';

const REFRESH = '/api/auth/refresh';
const LOGIN = '/api/auth/login';
const LOGOUT = '/api/auth/logout';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
  sessionStorage.clear();
});

/**
 * Builds an identity service whose client has loaded the first account.
 *
 * @returns The identity service.
 */
async function loaded(): Promise<FakeIdentity> {
  const identity = new FakeIdentity(true);
  await identity.client.initialize();
  return identity;
}

/**
 * Fills in and submits the form on screen.
 *
 * @param button - The submit button's name.
 */
async function submitCredentials(button: string): Promise<void> {
  fireEvent.change(await screen.findByLabelText('Email'), { target: { value: FAKE_EMAIL } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: FAKE_PASSWORD } });
  fireEvent.click(screen.getByRole('button', { name: button }));
}

describe('createConsoleAuth', () => {
  it('clears what the page held and reloads once when the account changes', async () => {
    const identity = await loaded();
    const read = vi.fn(() => Promise.resolve('first account'));
    await prefetchPolledQuery('held', read, { staleTimeMs: 60_000 });
    sessionStorage.setItem(INVITE_TOKEN_KEY, 'org.invite.secret');

    identity.userId = 'user-2';
    expect(await identity.client.refresh()).toBeNull();
    expect(await identity.client.refresh()).toBeNull();

    expect(identity.reloads).toBe(1);
    expect(identity.calls).toEqual([REFRESH, REFRESH]);
    expect(identity.calls).not.toContain(LOGOUT);
    expect(identity.client.getAccessToken()).toBeNull();
    expect(sessionStorage.getItem(INVITE_TOKEN_KEY)).toBeNull();
    await prefetchPolledQuery('held', read, { staleTimeMs: 60_000 });
    expect(read).toHaveBeenCalledTimes(2);
  });

  it('keeps the page when the same account refreshes', async () => {
    const identity = await loaded();

    expect(await identity.client.refresh()).not.toBeNull();

    expect(identity.reloads).toBe(0);
  });

  it('does not reload or drop a waiting invite on sign-out or expiry', async () => {
    sessionStorage.setItem(INVITE_TOKEN_KEY, 'org.invite.secret');
    const signedOut = await loaded();
    await signedOut.client.logout();
    const expired = await loaded();
    expired.hasSession = false;
    await expired.client.refresh();

    expect(signedOut.reloads + expired.reloads).toBe(0);
    expect(sessionStorage.getItem(INVITE_TOKEN_KEY)).toBe('org.invite.secret');
  });
});

describe('the management API after an account change', () => {
  it('rejects the request instead of sending it again under the new account', async () => {
    const identity = await loaded();
    const send = vi.fn(() => Promise.resolve(new Response('{}', { status: 401 })));
    const api = createFlagvaneApi(
      createApiClient({
        baseUrl: FAKE_API_BASE_URL,
        auth: identity.client,
        fetch: send,
        probePath: null,
        retries: 0,
      }),
    );
    identity.userId = 'user-2';

    await expect(
      api.createProject('org-1', { key: 'web', name: fakeProject('web', 'Web').name }),
    ).rejects.toBeInstanceOf(AccountChangedError);

    expect(send).toHaveBeenCalledTimes(1);
    expect(identity.reloads).toBe(1);
  });
});

describe('a token whose account cannot be read', () => {
  it('lands a page load on sign-in with the reason and no loop', async () => {
    const identity = new FakeIdentity(true);
    identity.userId = null;
    renderConsole(new FakeFlagvaneApi(), '/', identity);

    expect(await screen.findByText(ACCOUNT_UNKNOWN)).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Sign in' })).toBeTruthy();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(identity.calls).toEqual([REFRESH]);
    expect(identity.reloads).toBe(0);
  });

  it('keeps a refused sign-in on the form with the reason and no loop', async () => {
    const identity = new FakeIdentity(false);
    identity.userId = null;
    renderConsole(new FakeFlagvaneApi(), '/login', identity);

    await submitCredentials('Sign in');

    expect(await screen.findByText(ACCOUNT_UNKNOWN)).toBeTruthy();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeTruthy();
    expect(identity.calls).toEqual([REFRESH, LOGIN]);
    expect(identity.reloads).toBe(0);
  });

  it('lets the visitor sign in once the account can be read again', async () => {
    const identity = new FakeIdentity(true);
    identity.userId = null;
    renderConsole(new FakeFlagvaneApi(), '/', identity);
    await screen.findByText(ACCOUNT_UNKNOWN);

    identity.userId = 'user-1';
    await submitCredentials('Sign in');

    expect(await screen.findByRole('heading', { name: 'Choose an organization' })).toBeTruthy();
  });

  it('tells a refused registration the reason', async () => {
    const identity = new FakeIdentity(false);
    identity.registration = 'sign-in';
    identity.userId = null;
    renderConsole(new FakeFlagvaneApi(), '/register', identity);

    fireEvent.change(await screen.findByLabelText('Email'), {
      target: { value: 'grace@example.com' },
    });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: FAKE_PASSWORD } });
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }));

    expect(await screen.findByText(ACCOUNT_UNKNOWN)).toBeTruthy();
    expect(identity.reloads).toBe(0);
  });
});

/**
 * Tests for the accept-invite page: accepting, declining, signing in on the
 * way, and each refusal.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { FAKE_ORG_ID, FakeFlagvaneApi, fakeOrg } from '../../testing/fake-api';
import { FAKE_EMAIL, FAKE_PASSWORD, FakeIdentity } from '../../testing/fake-auth';
import { renderConsole } from '../../testing/render';
import { INVITE_LINK_INCOMPLETE } from './AcceptInvitePage';
import { captureInviteToken, dropInviteToken, heldInviteToken } from './invite-token';

/** A token shaped like the ones the API mails; not a real one. */
const TOKEN = 'org.invite.example-secret_1';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
  dropInviteToken();
  vi.restoreAllMocks();
  window.history.replaceState(null, '', '/');
});

/**
 * Opens an invite link the way the browser entry point does.
 *
 * @param api - The API.
 * @param identity - The identity service; defaults to one holding a session.
 */
function openLink(api: FakeFlagvaneApi, identity = new FakeIdentity(true)): void {
  window.history.replaceState(null, '', `/invites#${TOKEN}`);
  captureInviteToken();
  renderConsole(api, '/invites', identity);
}

/**
 * Builds an API whose invite is to Acme as an admin.
 *
 * @returns The API.
 */
function invitingApi(): FakeFlagvaneApi {
  const api = new FakeFlagvaneApi();
  api.invitedOrg = fakeOrg(FAKE_ORG_ID, 'Acme', 'admin');
  return api;
}

/** Fills in and submits an email and password form. */
function submitCredentials(email: string, button: string): void {
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: email } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: FAKE_PASSWORD } });
  fireEvent.click(screen.getByRole('button', { name: button }));
}

describe('AcceptInvitePage', () => {
  it('joins the org only when asked, says the role and forgets the token', async () => {
    const api = invitingApi();
    openLink(api);
    const accept = await screen.findByRole('button', { name: 'Accept invite' });
    expect(api.acceptedTokens).toEqual([]);
    fireEvent.click(accept);
    const heading = await screen.findByRole('heading', { name: 'You joined Acme' });
    await waitFor(() => {
      expect(document.activeElement).toBe(heading);
    });
    expect(screen.getByText('Your role is Admin.')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Open Acme' }).getAttribute('href')).toBe(
      `/orgs/${FAKE_ORG_ID}`,
    );
    expect(api.acceptedTokens).toEqual([TOKEN]);
    expect(heldInviteToken()).toBeNull();
  });

  it('never puts the token in a request URL, the address bar or the console', async () => {
    const logs = (['log', 'info', 'warn', 'error', 'debug'] as const).map((level) =>
      vi.spyOn(console, level),
    );
    const api = invitingApi();
    openLink(api);
    fireEvent.click(await screen.findByRole('button', { name: 'Accept invite' }));
    await screen.findByRole('heading', { name: 'You joined Acme' });
    expect(api.requestedUrls.join(' ')).not.toContain(TOKEN);
    expect(window.location.href).not.toContain(TOKEN);
    expect(JSON.stringify(logs.map((log) => log.mock.calls))).not.toContain(TOKEN);
  });

  it('sends a signed-out visitor to sign in, then back to accept', async () => {
    const api = invitingApi();
    openLink(api, new FakeIdentity(false));
    await screen.findByRole('heading', { name: 'Sign in' });
    submitCredentials(FAKE_EMAIL, 'Sign in');
    fireEvent.click(await screen.findByRole('button', { name: 'Accept invite' }));
    expect(await screen.findByRole('heading', { name: 'You joined Acme' })).toBeTruthy();
    expect(api.acceptedTokens).toEqual([TOKEN]);
  });

  it('comes back to accept after registering', async () => {
    const identity = new FakeIdentity(false);
    identity.registration = 'sign-in';
    openLink(invitingApi(), identity);
    fireEvent.click(await screen.findByRole('link', { name: 'Create an account' }));
    await screen.findByRole('heading', { name: 'Create an account' });
    submitCredentials('grace@example.com', 'Create account');
    fireEvent.click(await screen.findByRole('button', { name: 'Accept invite' }));
    expect(await screen.findByRole('heading', { name: 'You joined Acme' })).toBeTruthy();
  });

  it('declines without calling the API and forgets the token', async () => {
    const api = invitingApi();
    openLink(api);
    fireEvent.click(await screen.findByRole('button', { name: 'Decline' }));
    expect(await screen.findByRole('heading', { name: 'Invite declined' })).toBeTruthy();
    expect(api.acceptedTokens).toEqual([]);
    expect(heldInviteToken()).toBeNull();
  });

  it.each([
    [404, 'invite_not_found', /no longer valid/],
    [410, 'invite_expired', /has expired/],
    [409, 'already_member', /already belong/],
  ])('ends on a %i %s refusal', async (status, code, message) => {
    const api = invitingApi();
    api.inviteRefusal = { status, code };
    openLink(api);
    fireEvent.click(await screen.findByRole('button', { name: 'Accept invite' }));
    expect(await screen.findByRole('heading', { name: 'Invite not accepted' })).toBeTruthy();
    expect(screen.getByRole('alert').textContent).toMatch(message);
    expect(screen.queryByRole('button', { name: 'Accept invite' })).toBeNull();
    expect(heldInviteToken()).toBeNull();
  });

  it('lets the wrong account sign out, keeping the invite for the right one', async () => {
    const api = invitingApi();
    api.inviteRefusal = { status: 403, code: 'invite_wrong_account' };
    openLink(api);
    fireEvent.click(await screen.findByRole('button', { name: 'Accept invite' }));
    expect((await screen.findByRole('alert')).textContent).toMatch(/different email address/);
    fireEvent.click(screen.getByRole('button', { name: 'Use another account' }));
    await screen.findByRole('heading', { name: 'Sign in' });
    api.inviteRefusal = undefined;
    submitCredentials(FAKE_EMAIL, 'Sign in');
    fireEvent.click(await screen.findByRole('button', { name: 'Accept invite' }));
    expect(await screen.findByRole('heading', { name: 'You joined Acme' })).toBeTruthy();
  });

  it('says a full plan refused the invite and accepts once a seat is free', async () => {
    const api = invitingApi();
    api.inviteRefusal = { status: 402, code: 'seat_limit_reached' };
    openLink(api);
    fireEvent.click(await screen.findByRole('button', { name: 'Accept invite' }));
    expect((await screen.findByRole('alert')).textContent).toMatch(/no free seat/);
    api.inviteRefusal = undefined;
    fireEvent.click(screen.getByRole('button', { name: 'Accept invite' }));
    expect(await screen.findByRole('heading', { name: 'You joined Acme' })).toBeTruthy();
  });

  it('offers a verification link to an unverified account', async () => {
    const api = invitingApi();
    api.inviteRefusal = { status: 403, code: 'email_not_verified' };
    openLink(api);
    fireEvent.click(await screen.findByRole('button', { name: 'Accept invite' }));
    expect((await screen.findByRole('alert')).textContent).toMatch(/Verify your email address/);
    expect(screen.getByRole('button', { name: 'Send a new link' })).toBeTruthy();
  });

  it('says so when the link carries no token', async () => {
    renderConsole(new FakeFlagvaneApi(), '/invites', new FakeIdentity(false));
    expect((await screen.findByRole('alert')).textContent).toBe(INVITE_LINK_INCOMPLETE);
  });

  it('takes a second link opened in the same tab', async () => {
    const api = invitingApi();
    openLink(api);
    fireEvent.click(await screen.findByRole('button', { name: 'Decline' }));
    await screen.findByRole('heading', { name: 'Invite declined' });
    window.history.replaceState(null, '', '/invites#org.invite.second');
    act(() => {
      window.dispatchEvent(new HashChangeEvent('hashchange'));
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Accept invite' }));
    await waitFor(() => {
      expect(api.acceptedTokens).toEqual(['org.invite.second']);
    });
    expect(window.location.hash).toBe('');
  });

  it('has no accessibility violations, before and after accepting', async () => {
    openLink(invitingApi());
    const options = { rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } };
    const accept = await screen.findByRole('button', { name: 'Accept invite' });
    const asking = await axe.run(document.body, options);
    expect(asking.violations.map(({ id }) => id)).toEqual([]);
    fireEvent.click(accept);
    await screen.findByRole('heading', { name: 'You joined Acme' });
    const joined = await axe.run(document.body, options);
    expect(joined.violations.map(({ id }) => id)).toEqual([]);
  });
});

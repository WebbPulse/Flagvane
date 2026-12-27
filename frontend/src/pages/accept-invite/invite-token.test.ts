/**
 * Tests for taking an invite's token out of the URL.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  captureInviteToken,
  dropInviteToken,
  heldInviteToken,
  homeAfterSignIn,
} from './invite-token';

/** A token shaped like the ones the API mails; not a real one. */
const TOKEN = 'org.invite.example-secret_1';

afterEach(() => {
  vi.restoreAllMocks();
  dropInviteToken();
  window.history.replaceState(null, '', '/');
});

describe('captureInviteToken', () => {
  it('holds the token and clears it from the address and the history entry', () => {
    window.history.replaceState({ key: 'kept' }, '', `/invites?from=mail#${TOKEN}`);
    const entries = window.history.length;
    expect(captureInviteToken()).toBe(true);
    expect(heldInviteToken()).toBe(TOKEN);
    expect(window.location.href).not.toContain(TOKEN);
    expect(window.location.pathname + window.location.search).toBe('/invites?from=mail');
    expect(window.history.length).toBe(entries);
    expect(window.history.state).toEqual({ key: 'kept' });
  });

  it('leaves the fragment of any other page alone', () => {
    window.history.replaceState(null, '', `/orgs#${TOKEN}`);
    expect(captureInviteToken()).toBe(false);
    expect(heldInviteToken()).toBeNull();
    expect(window.location.hash).toBe(`#${TOKEN}`);
  });

  it('keeps the held token when the page is reopened without a fragment', () => {
    window.history.replaceState(null, '', `/invites#${TOKEN}`);
    captureInviteToken();
    expect(captureInviteToken()).toBe(false);
    expect(heldInviteToken()).toBe(TOKEN);
  });

  it('clears a damaged fragment and drops an older token', () => {
    window.history.replaceState(null, '', `/invites/#${TOKEN}`);
    captureInviteToken();
    window.history.replaceState(null, '', '/invites#half-a-token');
    expect(captureInviteToken()).toBe(true);
    expect(heldInviteToken()).toBeNull();
    expect(window.location.hash).toBe('');
  });

  it('holds the token in memory when session storage is blocked', () => {
    vi.spyOn(window, 'sessionStorage', 'get').mockImplementation(() => {
      throw new DOMException('Blocked', 'SecurityError');
    });
    window.history.replaceState(null, '', `/invites#${TOKEN}`);
    expect(captureInviteToken()).toBe(true);
    expect(heldInviteToken()).toBe(TOKEN);
    dropInviteToken();
    expect(heldInviteToken()).toBeNull();
  });
});

describe('homeAfterSignIn', () => {
  it('is the invite while one waits, then home', () => {
    expect(homeAfterSignIn()).toBe('/');
    window.history.replaceState(null, '', `/invites#${TOKEN}`);
    captureInviteToken();
    expect(homeAfterSignIn()).toBe('/invites');
    dropInviteToken();
    expect(homeAfterSignIn()).toBe('/');
  });
});

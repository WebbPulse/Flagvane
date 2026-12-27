/**
 * Holds the token of the invite link the visitor opened. The token arrives in
 * the URL fragment, is taken out of the address bar and the history entry at
 * once, and lives only in this tab until the invite is settled.
 */

import { INVITES_PATH } from '../../routes';

/** The session storage key the token is held under, through sign-in and reloads. */
export const INVITE_TOKEN_KEY = 'flagvane.invite-token';

/** What a token looks like: three dot-separated URL-safe parts, within the API's length limit. */
const TOKEN_PATTERN = /^(?=.{1,256}$)[\w-]+\.[\w-]+\.[\w-]+$/;

/** The token when session storage is unavailable. */
let memoryToken: string | null = null;

/**
 * Holds a token, or drops the held one.
 *
 * @param token - The token, or null to drop it.
 */
function holdInviteToken(token: string | null): void {
  memoryToken = token;
  try {
    if (token === null) {
      window.sessionStorage.removeItem(INVITE_TOKEN_KEY);
    } else {
      window.sessionStorage.setItem(INVITE_TOKEN_KEY, token);
    }
  } catch {
    return;
  }
}

/**
 * Takes the token out of an invite link: clears the fragment from the current
 * history entry, then holds the token. A fragment that is no token is cleared
 * and drops any token held before, so a damaged link never accepts an older
 * invite. Any other URL is left alone.
 *
 * Call it before the router, the API client or any page reads the URL.
 *
 * @returns Whether the URL was an invite link with a fragment.
 */
export function captureInviteToken(): boolean {
  const { hash, pathname, search } = window.location;
  if (pathname.replace(/\/+$/, '') !== INVITES_PATH || hash.length < 2) {
    return false;
  }
  window.history.replaceState(window.history.state, '', `${pathname}${search}`);
  const token = hash.slice(1);
  holdInviteToken(TOKEN_PATTERN.test(token) ? token : null);
  return true;
}

/**
 * Reads the held token.
 *
 * @returns The token, or null when no invite is waiting.
 */
export function heldInviteToken(): string | null {
  try {
    return window.sessionStorage.getItem(INVITE_TOKEN_KEY) ?? memoryToken;
  } catch {
    return memoryToken;
  }
}

/** Forgets the held token, once the invite is accepted, declined or dead. */
export function dropInviteToken(): void {
  holdInviteToken(null);
}

/**
 * Where a visitor who signs in or registers lands: the invite waiting for
 * them, or home.
 *
 * @returns The path.
 */
export function homeAfterSignIn(): string {
  return heldInviteToken() === null ? '/' : INVITES_PATH;
}

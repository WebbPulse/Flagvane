/**
 * The console's session client: what happens to the page when its session ends
 * because the browser now belongs to another account, and how a sign-in whose
 * account cannot be read is recognised.
 */

import { clearSharedReads } from '@webbpulse/api-client';
import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import {
  AuthSessionEndedError,
  createAuthClient,
  type AuthClient,
  type AuthClientOptions,
} from '@webbpulse/auth';

import { dropInviteToken } from './pages/accept-invite/invite-token';

/** Shown when a sign-in or a page load is refused because its account cannot be read. */
export const ACCOUNT_UNKNOWN =
  'We could not confirm which account this is, so you are signed out. Try signing in again.';

/** The session client's options, without the ending handler the console supplies. */
export type ConsoleAuthOptions = Omit<AuthClientOptions, 'onSessionEnded'>;

/** Loads the current page again. */
function reloadPage(): void {
  window.location.reload();
}

/**
 * Whether a session was refused because its account cannot be read.
 *
 * @param error - The session's error, or the value a sign-in rejected with.
 * @returns True for that refusal.
 */
export function isAccountUnknown(error: unknown): boolean {
  return error instanceof AuthSessionEndedError && error.reason === 'account-unknown';
}

/**
 * Builds the console's session client. When the browser's session moves to
 * another account, the page drops what it held for the earlier one, in memory
 * and in session storage, and loads again under the new account. The server's
 * sign-out is not called, and no other ending reloads the page.
 *
 * @param options - The session client's options.
 * @param reload - Loads the page again; defaults to a browser reload.
 * @returns The session client.
 */
export function createConsoleAuth(
  options: ConsoleAuthOptions,
  reload: () => void = reloadPage,
): AuthClient {
  return createAuthClient({
    ...options,
    onSessionEnded: ({ reason }) => {
      if (reason !== 'account-changed') {
        return;
      }
      clearPolledQueryCache();
      clearSharedReads();
      dropInviteToken();
      reload();
    },
  });
}

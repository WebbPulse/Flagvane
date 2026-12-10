/**
 * The access token source the API client reads on every request. The console
 * takes it as an injected `AuthTokenProvider`, the interface
 * `@webbpulse/auth`'s client implements, so the shared session can replace it
 * without touching the API layer.
 */

import type { AuthTokenProvider } from '@webbpulse/api-client';

/**
 * Builds a provider that holds one access token in memory and never refreshes
 * it, for a token obtained outside the console until the shared sign-in lands.
 *
 * @param initialToken - The token to start with, or null for no session.
 * @returns The provider and a setter for its token.
 */
export function createStaticTokenProvider(initialToken: string | null = null): AuthTokenProvider & {
  setAccessToken: (token: string | null) => void;
} {
  let token = initialToken;
  return {
    getAccessToken: () => token,
    refresh: () => Promise.resolve(token),
    setAccessToken: (next) => {
      token = next;
    },
  };
}

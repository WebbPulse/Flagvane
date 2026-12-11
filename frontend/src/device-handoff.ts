/**
 * The `flagvane login` device approval hand-off a sign-in URL can carry.
 */

import { identityReturnUrl } from '@webbpulse/auth';
import { FRESH_LOGIN_PROMPT, RETURN_TO_PARAM } from '@webbpulse/auth/react-router';

/** Where the identity routes serve the `flagvane login` approval page. */
export const DEVICE_APPROVAL_PATH = '/api/auth/device';

/** What a sign-in hand-off from the device approval page asks for. */
export interface DeviceHandOff {
  /** The approval page to send the browser back to once signed in. */
  returnTo: string;
  /** Whether a fresh sign-in is required even over a live session. */
  reauthenticate: boolean;
}

/**
 * Reads the device approval hand-off a sign-in URL carries.
 *
 * The approval page sends a browser to sign-in with `returnTo`, and with
 * `prompt=login` when its session is too old to approve. Only the approval page
 * on the identity origin is honoured, with its own query and nothing else, so
 * the parameter cannot bounce a visitor to any other page or site.
 *
 * @param search - The sign-in page's query string.
 * @param identityOrigin - The origin the approval page must sit on; empty
 *   means the page's own origin.
 * @param pageOrigin - The console's own origin; defaults to the browser's.
 * @returns The hand-off, or null when the URL carries no acceptable one.
 */
export function deviceHandOff(
  search: string,
  identityOrigin: string,
  pageOrigin?: string,
): DeviceHandOff | null {
  const params = new URLSearchParams(search);
  const returnTo = identityReturnUrl(params.get(RETURN_TO_PARAM), {
    identityOrigin,
    path: DEVICE_APPROVAL_PATH,
    ...(pageOrigin === undefined ? {} : { pageOrigin }),
  });
  if (returnTo === null) {
    return null;
  }
  return { returnTo, reauthenticate: params.get('prompt') === FRESH_LOGIN_PROMPT };
}

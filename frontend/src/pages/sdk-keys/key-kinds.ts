/**
 * How the console names and explains the kinds of SDK key.
 */

import type { SdkKeyKind } from '../../api/schemas';

/** The name of each kind. */
export const KEY_KIND_LABELS: Readonly<Record<SdkKeyKind, string>> = {
  server: 'Server',
  client: 'Client',
};

/** What each kind can read and where it belongs. */
export const KEY_KIND_HINTS: Readonly<Record<SdkKeyKind, string>> = {
  server: 'Reads every flag and its targeting. Keep it on your servers.',
  client: 'Only reads client-side flags, so it can ship in a browser or mobile app.',
};

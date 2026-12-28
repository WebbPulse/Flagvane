/**
 * Registers the privacy policy.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import { PRIVACY_PATH } from '../../routes';
import type { ConsolePage } from '../console-page';

/** The privacy policy, open to visitors without a session. */
export const page: ConsolePage = {
  path: PRIVACY_PATH.slice(1),
  scope: 'public',
  component: lazyWithRecovery(() =>
    import('./PrivacyPage').then((module) => ({ default: module.PrivacyPage })),
  ),
};

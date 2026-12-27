/**
 * Registers the page an invite email links to.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import { INVITES_PATH } from '../../routes';
import type { ConsolePage } from '../console-page';

/** The accept-invite page. */
export const page: ConsolePage = {
  path: INVITES_PATH.slice(1),
  scope: 'public',
  component: lazyWithRecovery(() =>
    import('./AcceptInvitePage').then((module) => ({ default: module.AcceptInvitePage })),
  ),
};

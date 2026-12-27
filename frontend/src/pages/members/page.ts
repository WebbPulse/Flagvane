/**
 * Registers an org's members page.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import type { ConsolePage } from '../console-page';

/** The members page. */
export const page: ConsolePage = {
  path: 'members',
  scope: 'org',
  component: lazyWithRecovery(() =>
    import('./MembersPage').then((module) => ({ default: module.MembersPage })),
  ),
  nav: { label: 'Members', section: 'Organization', order: 10 },
};

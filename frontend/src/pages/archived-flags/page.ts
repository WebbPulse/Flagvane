/**
 * Registers a project's archived flags page.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import type { ConsolePage } from '../console-page';

/** The archived flags page. */
export const page: ConsolePage = {
  path: 'flags/archived',
  scope: 'project',
  component: lazyWithRecovery(() =>
    import('./ArchivedFlagsPage').then((module) => ({ default: module.ArchivedFlagsPage })),
  ),
  nav: { label: 'Archived flags', section: 'Flags', order: 20 },
};

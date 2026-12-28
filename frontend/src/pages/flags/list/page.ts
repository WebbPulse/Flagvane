/**
 * Registers a project's flag list, the project's home page.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import type { ConsolePage } from '../../console-page';

/** The flag list. */
export const page: ConsolePage = {
  path: '',
  scope: 'project',
  component: lazyWithRecovery(() =>
    import('../../../components/FlagList').then((module) => ({ default: module.FlagList })),
  ),
  nav: { label: 'Flags', section: 'Flags', order: 10 },
};

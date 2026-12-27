/**
 * Registers a flag's edit page.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import type { ConsolePage } from '../../console-page';

/** The flag edit page. */
export const page: ConsolePage = {
  path: 'flags/:flag',
  scope: 'project',
  component: lazyWithRecovery(() =>
    import('../../../components/FlagEditPage').then((module) => ({
      default: module.FlagEditPage,
    })),
  ),
};

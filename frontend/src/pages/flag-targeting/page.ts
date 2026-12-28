/**
 * Registers the page editing a flag's targeting in one environment.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import type { ConsolePage } from '../console-page';

/** The targeting page, reached from the flag list and a flag's edit page. */
export const page: ConsolePage = {
  path: 'flags/:flag/environments/:environment',
  scope: 'project',
  component: lazyWithRecovery(() =>
    import('./FlagTargetingPage').then((module) => ({ default: module.FlagTargetingPage })),
  ),
};

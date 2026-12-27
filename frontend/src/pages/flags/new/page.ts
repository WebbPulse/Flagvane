/**
 * Registers the form creating a flag in a project.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import type { ConsolePage } from '../../console-page';

/** The flag creation form. */
export const page: ConsolePage = {
  path: 'flags/new',
  scope: 'project',
  component: lazyWithRecovery(() =>
    import('../../../components/FlagCreatePage').then((module) => ({
      default: module.FlagCreatePage,
    })),
  ),
};

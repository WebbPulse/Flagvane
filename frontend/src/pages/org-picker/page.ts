/**
 * Registers the org picker, the signed-in home page.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import type { ConsolePage } from '../console-page';

/** The org picker. */
export const page: ConsolePage = {
  path: '',
  scope: 'account',
  component: lazyWithRecovery(() =>
    import('../../components/OrgPicker').then((module) => ({ default: module.OrgPicker })),
  ),
};

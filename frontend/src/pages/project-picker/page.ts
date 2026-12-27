/**
 * Registers an org's project picker, the org's home page.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import type { ConsolePage } from '../console-page';

/** The project picker. */
export const page: ConsolePage = {
  path: '',
  scope: 'org',
  component: lazyWithRecovery(() =>
    import('../../components/ProjectPicker').then((module) => ({ default: module.ProjectPicker })),
  ),
};

/**
 * Registers a project's settings page.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import type { ConsolePage } from '../console-page';

/** The project settings page. */
export const page: ConsolePage = {
  path: 'settings',
  scope: 'project',
  component: lazyWithRecovery(() =>
    import('./ProjectSettingsPage').then((module) => ({ default: module.ProjectSettingsPage })),
  ),
  nav: { label: 'Settings', section: 'Project', order: 90 },
};

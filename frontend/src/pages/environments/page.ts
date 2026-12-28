/**
 * The page managing a project's environments.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import type { ConsolePage } from '../console-page';

/** Lists the project's environments at `/orgs/:org/projects/:project/environments`. */
export const page: ConsolePage = {
  path: 'environments',
  scope: 'project',
  component: lazyWithRecovery(() =>
    import('./EnvironmentsPage').then((module) => ({ default: module.EnvironmentsPage })),
  ),
  nav: { label: 'Environments', section: 'Project', order: 10 },
};

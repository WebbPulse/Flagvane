/**
 * The page managing the SDK keys of a project's environments.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import type { ConsolePage } from '../console-page';

/** Lists an environment's SDK keys at `/orgs/:org/projects/:project/sdk-keys`. */
export const page: ConsolePage = {
  path: 'sdk-keys',
  scope: 'project',
  component: lazyWithRecovery(() =>
    import('./SdkKeysPage').then((module) => ({ default: module.SdkKeysPage })),
  ),
  nav: { label: 'SDK keys', section: 'Project', order: 20 },
};

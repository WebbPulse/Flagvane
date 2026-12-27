/**
 * Registers the terms of service.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import { TERMS_PATH } from '../../routes';
import type { ConsolePage } from '../console-page';

/** The terms of service, open to visitors without a session. */
export const page: ConsolePage = {
  path: TERMS_PATH.slice(1),
  scope: 'public',
  component: lazyWithRecovery(() =>
    import('./TermsPage').then((module) => ({ default: module.TermsPage })),
  ),
};

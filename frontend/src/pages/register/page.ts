/**
 * Registers the registration page.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import { REGISTER_PATH } from '../../routes';
import type { ConsolePage } from '../console-page';

/** The registration page. */
export const page: ConsolePage = {
  path: REGISTER_PATH.slice(1),
  scope: 'public',
  component: lazyWithRecovery(() =>
    import('./RegisterRoute').then((module) => ({ default: module.RegisterRoute })),
  ),
};

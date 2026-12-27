/**
 * Registers the sign-in page.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import { SIGN_IN_PATH } from '../../routes';
import type { ConsolePage } from '../console-page';

/** The sign-in page. */
export const page: ConsolePage = {
  path: SIGN_IN_PATH.slice(1),
  scope: 'public',
  component: lazyWithRecovery(() =>
    import('./SignInRoute').then((module) => ({ default: module.SignInRoute })),
  ),
};

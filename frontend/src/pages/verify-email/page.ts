/**
 * Registers the email verification page a verification email links to.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import { VERIFY_EMAIL_PATH } from '../../routes';
import type { ConsolePage } from '../console-page';

/** The email verification page. */
export const page: ConsolePage = {
  path: VERIFY_EMAIL_PATH.slice(1),
  scope: 'public',
  component: lazyWithRecovery(() =>
    import('../../components/VerifyEmailPage').then((module) => ({
      default: module.VerifyEmailPage,
    })),
  ),
};

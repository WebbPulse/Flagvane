/**
 * Registers an org's billing page.
 */

import { lazyWithRecovery } from '@webbpulse/app-shell';

import type { ConsolePage } from '../console-page';

/** The billing page; its path matches the one the API builds for Stripe to return to. */
export const page: ConsolePage = {
  path: 'billing',
  scope: 'org',
  component: lazyWithRecovery(() =>
    import('./BillingRoute').then((module) => ({ default: module.BillingRoute })),
  ),
  nav: { label: 'Billing', section: 'Organization', order: 20 },
};

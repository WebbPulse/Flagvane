/**
 * The billing route: an org's billing page.
 */

import { BillingPage } from '../../components/BillingPage';
import type { PageProps } from '../console-page';

/**
 * Renders the org's billing page, sending the browser out to Stripe through
 * the console's redirect.
 *
 * @param props - The redirect out of the console.
 * @returns The billing page.
 */
export function BillingRoute({ redirect }: PageProps) {
  return <BillingPage redirect={redirect} />;
}

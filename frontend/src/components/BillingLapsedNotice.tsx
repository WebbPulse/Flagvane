/**
 * The way back to billing after a write was refused because the org's
 * subscription lapsed.
 */

import { Link } from 'react-router-dom';

import { isBillingLapsed } from '../api/errors';
import { billingPath } from '../routes';

/** Props of {@link BillingLapsedNotice}. */
export interface BillingLapsedNoticeProps {
  /** The org id. */
  org: string;
  /** The errors of the page's writes, `null` for a write that did not fail. */
  errors: readonly unknown[];
}

/**
 * Links to the org's billing page when any of the errors is a 402
 * `billing_lapsed` refusal; the refusal's own message is shown by the page.
 *
 * @param props - The org and the errors.
 * @returns The link, or nothing.
 */
export function BillingLapsedNotice({ org, errors }: BillingLapsedNoticeProps) {
  if (!errors.some(isBillingLapsed)) {
    return null;
  }
  return (
    <p>
      <Link to={billingPath(org)}>Update billing</Link> to make changes again. Flags keep serving
      their last configuration.
    </p>
  );
}

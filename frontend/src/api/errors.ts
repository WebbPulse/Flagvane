/**
 * The API's refusals the console treats specially.
 */

import { getErrorCode } from '@webbpulse/api-client';

/** The `error_code` of a write refused with 402 because the org's subscription lapsed. */
export const BILLING_LAPSED_ERROR_CODE = 'billing_lapsed';

/**
 * Whether a failed request was refused because the org's subscription lapsed,
 * which leaves its configuration read-only until billing is fixed.
 *
 * @param error - The request's error, or `null` when it did not fail.
 * @returns True for a 402 `billing_lapsed` refusal.
 */
export function isBillingLapsed(error: unknown): boolean {
  return getErrorCode(error) === BILLING_LAPSED_ERROR_CODE;
}

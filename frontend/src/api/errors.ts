/**
 * The API's refusals the console treats specially.
 */

import { getErrorCode } from '@webbpulse/api-client';

/** The `error_code` of a write refused with 402 because the org's subscription lapsed. */
export const BILLING_LAPSED_ERROR_CODE = 'billing_lapsed';

/** The `error_code` of a create refused with 409 because its key is held, by an archived record too. */
export const ALREADY_EXISTS_ERROR_CODE = 'already_exists';

/** The `error_code` of a write refused with 409 because the record changed since it was read. */
export const VERSION_CONFLICT_ERROR_CODE = 'version_conflict';

/**
 * Whether a failed write was refused because someone else changed the record
 * after it was read, so saving would have overwritten their change.
 *
 * @param error - The request's error, or `null` when it did not fail.
 * @returns True for a 409 `version_conflict` refusal.
 */
export function isVersionConflict(error: unknown): boolean {
  return getErrorCode(error) === VERSION_CONFLICT_ERROR_CODE;
}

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

/**
 * Tests for recognising the API's special refusals.
 */

import { ApiError } from '@webbpulse/api-client';
import { describe, expect, it } from 'vitest';

import { isBillingLapsed } from './errors';

/**
 * Builds an API error carrying a WebbPulse envelope.
 *
 * @param status - The HTTP status.
 * @param errorCode - The envelope's error code.
 * @returns The error.
 */
function refusal(status: number, errorCode: string): ApiError {
  return new ApiError({
    status,
    statusText: 'Refused',
    body: { success: false, status, message: 'Refused.', request_id: 'req', error_code: errorCode },
    url: 'fake',
    method: 'POST',
  });
}

describe('isBillingLapsed', () => {
  it('recognises a 402 billing_lapsed refusal', () => {
    expect(isBillingLapsed(refusal(402, 'billing_lapsed'))).toBe(true);
  });

  it('ignores other refusals, non-API errors and no error', () => {
    expect(isBillingLapsed(refusal(403, 'org_suspended'))).toBe(false);
    expect(isBillingLapsed(new Error('network'))).toBe(false);
    expect(isBillingLapsed(null)).toBe(false);
  });
});

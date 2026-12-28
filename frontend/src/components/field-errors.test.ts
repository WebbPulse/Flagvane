/**
 * Tests for reading field errors off schema failures and API refusals.
 */

import { ApiError } from '@webbpulse/api-client';
import { describe, expect, it } from 'vitest';

import { apiFieldErrors, issueFieldErrors } from './field-errors';

/**
 * Builds a 422 refusal with the given details.
 *
 * @param details - The envelope's `details`.
 * @returns The error.
 */
function refusal(details: unknown): ApiError {
  return new ApiError({
    status: 422,
    statusText: 'Unprocessable Entity',
    body: { success: false, status: 422, message: 'Invalid.', request_id: 'r', details },
    url: 'fake',
    method: 'POST',
  });
}

describe('issueFieldErrors', () => {
  it('keeps the first message of each field', () => {
    expect(
      issueFieldErrors([
        { path: ['key'], message: 'one' },
        { path: ['key'], message: 'two' },
        { path: ['name'], message: 'three' },
      ]),
    ).toEqual({ key: 'one', name: 'three' });
  });
});

describe('apiFieldErrors', () => {
  it('reads the fields a refusal names', () => {
    expect(apiFieldErrors(refusal([{ field: 'name', message: 'Too long.' }]))).toEqual({
      name: 'Too long.',
    });
  });

  it('ignores refusals and entries naming no field', () => {
    expect(apiFieldErrors(refusal([{ message: 'No field.' }, 'text']))).toEqual({});
    expect(apiFieldErrors(refusal({ limit: 3 }))).toEqual({});
    expect(apiFieldErrors(new Error('offline'))).toEqual({});
    expect(apiFieldErrors(null)).toEqual({});
  });
});

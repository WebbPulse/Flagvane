/**
 * What went wrong with each field of a form, from the console's own checks or
 * from the API's refusal.
 */

import { ApiError, getWebbPulseError } from '@webbpulse/api-client';
import { z } from 'zod';

/** The first problem of each field, by field name; fields without one are absent. */
export type FieldErrors = Readonly<Partial<Record<string, string>>>;

/** One entry of the `details` a 422 refusal lists. */
const fieldDetailSchema = z.object({ field: z.string(), message: z.string() });

/**
 * Keeps the first message of each field.
 *
 * @param problems - Field and message pairs, in order.
 * @returns The messages by field.
 */
function firstByField(problems: readonly (readonly [field: string, message: string])[]) {
  const errors: Partial<Record<string, string>> = {};
  for (const [field, message] of problems) {
    errors[field] ??= message;
  }
  return errors;
}

/**
 * Reads the field errors off a schema failure.
 *
 * @param issues - The schema's issues.
 * @returns The messages by field.
 */
export function issueFieldErrors(
  issues: readonly { path: readonly PropertyKey[]; message: string }[],
): FieldErrors {
  return firstByField(
    issues.map(({ path, message }) => [path.map(String).join('.'), message] as const),
  );
}

/**
 * Reads the field errors off a refused request.
 *
 * @param error - The request's error, or `null` when it did not fail.
 * @returns The messages by field; empty when the refusal names no field.
 */
export function apiFieldErrors(error: unknown): FieldErrors {
  if (!(error instanceof ApiError)) {
    return {};
  }
  const { details } = getWebbPulseError(error);
  if (!Array.isArray(details)) {
    return {};
  }
  return firstByField(
    details.flatMap((detail) => {
      const parsed = fieldDetailSchema.safeParse(detail);
      return parsed.success ? [[parsed.data.field, parsed.data.message] as const] : [];
    }),
  );
}

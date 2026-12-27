/**
 * Who the signed-in user is, read from their access token.
 */

import { z } from 'zod';

/** The access token claim naming the user. */
const subjectSchema = z.object({ sub: z.string().min(1) });

/**
 * Reads the signed-in user's id from their access token without verifying it,
 * so a page can mark which record is theirs. The API alone decides what the
 * user may do.
 *
 * @param token - The access token, or null when none is held.
 * @returns The user id, or null when the token does not carry one.
 */
export function readCallerId(token: string | null): string | null {
  const payload = token?.split('.')[1];
  if (payload === undefined) {
    return null;
  }
  try {
    const binary = atob(payload.replaceAll('-', '+').replaceAll('_', '/'));
    const bytes = Uint8Array.from(binary, (character) => character.charCodeAt(0));
    const claims: unknown = JSON.parse(new TextDecoder().decode(bytes));
    return subjectSchema.safeParse(claims).data?.sub ?? null;
  } catch {
    return null;
  }
}

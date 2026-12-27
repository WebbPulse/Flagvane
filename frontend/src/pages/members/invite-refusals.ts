/**
 * How refusals to send an invite read to the owner or admin sending it.
 */

import type { ErrorMessageOptions } from '@webbpulse/api-client';

/** The wording of each refusal the API's own message does not explain enough, by `error_code`. */
export const INVITE_REFUSALS: NonNullable<ErrorMessageOptions['overrides']> = {
  seat_limit_reached: () =>
    'Your plan has no free seat: members and pending invites fill it. Remove a member, revoke an invite, or upgrade on the Billing page.',
};

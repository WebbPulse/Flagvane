/**
 * The client calls over invites: list an org's pending ones, send, resend and
 * revoke them, and accept one as the signed-in user.
 */

import type { ApiClient } from '@webbpulse/api-client';
import { ORG_ROLES, parseOrgSummary, type OrgRole, type OrgSummary } from '@webbpulse/tenancy';
import { z } from 'zod';

import { API_PREFIX } from './flagvane';
import { parseBody } from './members';

/** The path accepting an invite, which takes the token in its body only. */
const ACCEPT_PATH = '/me/invites/accept';

/** One invite not yet accepted or revoked, as the invite routes answer it. */
export const pendingInviteSchema = z.object({
  invite_id: z.string().min(1),
  email: z.string().min(1),
  role: z.enum(ORG_ROLES),
  invited_by: z.string().min(1),
  created_at: z.iso.datetime({ offset: true }),
  expires_at: z.iso.datetime({ offset: true }),
  expired: z.boolean(),
});

/** A parsed {@link pendingInviteSchema}. */
export type PendingInvite = z.infer<typeof pendingInviteSchema>;

/** An invite that was just sent or resent, and whether its mail went. */
export const inviteDeliverySchema = pendingInviteSchema.extend({ email_sent: z.boolean() });

/** A parsed {@link inviteDeliverySchema}. */
export type InviteDelivery = z.infer<typeof inviteDeliverySchema>;

/** Every pending invite of an org, oldest first. */
const pendingInvitesSchema = z.array(pendingInviteSchema);

/** The body of a new invite. */
export const inviteCreateSchema = z.object({
  email: z
    .string()
    .trim()
    .max(254, 'Enter a shorter email address.')
    .pipe(z.email('Enter a valid email address.')),
  role: z.enum(ORG_ROLES),
});

/** A parsed {@link inviteCreateSchema}. */
export type InviteCreate = z.infer<typeof inviteCreateSchema>;

/** Options of {@link listInvites}. */
export interface ListInvitesOptions {
  /** Aborts the request. */
  signal?: AbortSignal;
}

/**
 * The path of an org's invite collection.
 *
 * @param org - The org id.
 * @returns The path.
 */
function invitesApiPath(org: string): string {
  return `${API_PREFIX}/orgs/${encodeURIComponent(org)}/invites`;
}

/**
 * The path of an action on one invite.
 *
 * @param org - The org id.
 * @param inviteId - The invite's id.
 * @param action - The action.
 * @returns The path.
 */
function inviteActionPath(org: string, inviteId: string, action: 'resend' | 'revoke'): string {
  return `${invitesApiPath(org)}/${encodeURIComponent(inviteId)}/${action}`;
}

/**
 * Lists an org's pending invites, expired ones included, oldest first. Only
 * owners and admins may.
 *
 * @param http - The HTTP client.
 * @param org - The org id.
 * @param options - The abort signal.
 * @returns The invites.
 * @throws ApiResponseShapeError When the response is not a list of invites.
 */
export async function listInvites(
  http: ApiClient,
  org: string,
  options: ListInvitesOptions = {},
): Promise<PendingInvite[]> {
  const path = invitesApiPath(org);
  const response = await http.get(path, options);
  return parseBody(pendingInvitesSchema, path, response.data);
}

/**
 * Invites an address to an org and mails it a link.
 *
 * @param http - The HTTP client.
 * @param org - The org id.
 * @param email - The address to invite.
 * @param role - The role accepting grants.
 * @returns The invite, and whether its mail went.
 * @throws ApiResponseShapeError When the response is not a sent invite.
 */
export async function createInvite(
  http: ApiClient,
  org: string,
  email: string,
  role: OrgRole,
): Promise<InviteDelivery> {
  const path = invitesApiPath(org);
  const response = await http.post(path, { email, role });
  return parseBody(inviteDeliverySchema, path, response.data);
}

/**
 * Mails an invite again with a new link and expiry; the earlier link stops
 * working.
 *
 * @param http - The HTTP client.
 * @param org - The org id.
 * @param inviteId - The invite's id.
 * @returns The invite, and whether its mail went.
 * @throws ApiResponseShapeError When the response is not a sent invite.
 */
export async function resendInvite(
  http: ApiClient,
  org: string,
  inviteId: string,
): Promise<InviteDelivery> {
  const path = inviteActionPath(org, inviteId, 'resend');
  const response = await http.post(path);
  return parseBody(inviteDeliverySchema, path, response.data);
}

/**
 * Withdraws a pending invite, so its link stops working.
 *
 * @param http - The HTTP client.
 * @param org - The org id.
 * @param inviteId - The invite's id.
 */
export async function revokeInvite(http: ApiClient, org: string, inviteId: string): Promise<void> {
  await http.post(inviteActionPath(org, inviteId, 'revoke'));
}

/**
 * Joins the org an invite link is for, as the signed-in user.
 *
 * @param http - The HTTP client.
 * @param token - The token from the link, sent in the body so no access log
 *   records it.
 * @returns The org and the role the user now holds in it.
 */
export async function acceptInvite(http: ApiClient, token: string): Promise<OrgSummary> {
  const response = await http.post(ACCEPT_PATH, { token });
  return parseOrgSummary(response.data);
}

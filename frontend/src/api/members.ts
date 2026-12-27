/**
 * The client calls over an org's members: list them, change a role, remove a
 * member, or leave.
 */

import type { ApiClient } from '@webbpulse/api-client';
import { ORG_ROLES, type OrgRole } from '@webbpulse/tenancy';
import { z } from 'zod';

import { API_PREFIX, ApiResponseShapeError } from './flagvane';

/** One member of an org, as the member routes answer it. */
export const orgMemberSchema = z.object({
  user_id: z.string().min(1),
  role: z.enum(ORG_ROLES),
  created_at: z.iso.datetime({ offset: true }),
});

/** A parsed {@link orgMemberSchema}. */
export type OrgMember = z.infer<typeof orgMemberSchema>;

/** Every member of an org, oldest membership first. */
const orgMembersSchema = z.array(orgMemberSchema);

/** Options of {@link listMembers}. */
export interface ListMembersOptions {
  /** Aborts the request. */
  signal?: AbortSignal;
}

/**
 * The path of an org's member collection.
 *
 * @param org - The org id.
 * @returns The path.
 */
function membersApiPath(org: string): string {
  return `${API_PREFIX}/orgs/${encodeURIComponent(org)}/members`;
}

/**
 * The path of one member of an org.
 *
 * @param org - The org id.
 * @param userId - The member's user id.
 * @returns The path.
 */
function memberApiPath(org: string, userId: string): string {
  return `${membersApiPath(org)}/${encodeURIComponent(userId)}`;
}

/**
 * Validates a response body against its schema.
 *
 * @param schema - The schema.
 * @param path - The request path, for the error.
 * @param body - The response body.
 * @returns The parsed body.
 * @throws ApiResponseShapeError When the body does not match.
 */
export function parseBody<T>(schema: z.ZodType<T>, path: string, body: unknown): T {
  const result = schema.safeParse(body);
  if (!result.success) {
    throw new ApiResponseShapeError(path, z.prettifyError(result.error));
  }
  return result.data;
}

/**
 * Lists every member of an org, oldest membership first. The route answers the
 * whole list at once.
 *
 * @param http - The HTTP client.
 * @param org - The org id.
 * @param options - The abort signal.
 * @returns The members.
 * @throws ApiResponseShapeError When the response is not a list of members.
 */
export async function listMembers(
  http: ApiClient,
  org: string,
  options: ListMembersOptions = {},
): Promise<OrgMember[]> {
  const path = membersApiPath(org);
  const response = await http.get(path, options);
  return parseBody(orgMembersSchema, path, response.data);
}

/**
 * Changes a member's role. The API refuses a change that would leave the org
 * with no owner, and any change to or into an owner by someone who is not one.
 *
 * @param http - The HTTP client.
 * @param org - The org id.
 * @param userId - The member's user id.
 * @param role - The new role.
 * @returns The member with the new role.
 * @throws ApiResponseShapeError When the response is not a member.
 */
export async function changeMemberRole(
  http: ApiClient,
  org: string,
  userId: string,
  role: OrgRole,
): Promise<OrgMember> {
  const path = memberApiPath(org, userId);
  const response = await http.patch(path, { role });
  return parseBody(orgMemberSchema, path, response.data);
}

/**
 * Removes a member from an org.
 *
 * @param http - The HTTP client.
 * @param org - The org id.
 * @param userId - The member's user id.
 */
export async function removeMember(http: ApiClient, org: string, userId: string): Promise<void> {
  await http.delete(memberApiPath(org, userId));
}

/**
 * Leaves an org as the signed-in user, which any member may do.
 *
 * @param http - The HTTP client.
 * @param org - The org id.
 */
export async function leaveOrg(http: ApiClient, org: string): Promise<void> {
  await http.delete(`${API_PREFIX}/orgs/${encodeURIComponent(org)}/membership`);
}

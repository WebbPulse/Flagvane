/**
 * Tests for the member calls: their paths, bodies and boundary parsing.
 */

import { createApiClient, type ApiClient } from '@webbpulse/api-client';
import { describe, expect, it } from 'vitest';

import { ApiResponseShapeError } from './flagvane';
import { changeMemberRole, leaveOrg, listMembers, removeMember } from './members';

/** The member the fake server answers with. */
const MEMBER = { user_id: 'user/2', role: 'member', created_at: '2026-12-09T12:00:00Z' };

/**
 * Builds a client over a fake server answering every request the same way.
 *
 * @param status - The status to answer with.
 * @param body - The JSON body, or null for none.
 * @returns The client and the requests it sent, as method, path and body.
 */
function clientAnswering(status: number, body: unknown): { http: ApiClient; seen: string[] } {
  const seen: string[] = [];
  const http = createApiClient({
    baseUrl: 'https://api.test',
    probePath: null,
    retries: 0,
    fetch: async (input, init) => {
      const request = new Request(input, init);
      const path = new URL(request.url).pathname;
      seen.push(`${request.method} ${path} ${await request.text()}`.trim());
      return new Response(body === null ? null : JSON.stringify(body), {
        status,
        headers: { 'content-type': 'application/json' },
      });
    },
  });
  return { http, seen };
}

describe('the member calls', () => {
  it('lists the members', async () => {
    const { http, seen } = clientAnswering(200, [MEMBER]);
    await expect(listMembers(http, 'org-1')).resolves.toEqual([MEMBER]);
    expect(seen).toEqual(['GET /v1/orgs/org-1/members']);
  });

  it('sends only the new role, to the encoded member path', async () => {
    const { http, seen } = clientAnswering(200, { ...MEMBER, role: 'admin' });
    await expect(changeMemberRole(http, 'org-1', 'user/2', 'admin')).resolves.toEqual({
      ...MEMBER,
      role: 'admin',
    });
    expect(seen).toEqual(['PATCH /v1/orgs/org-1/members/user%2F2 {"role":"admin"}']);
  });

  it('removes a member', async () => {
    const { http, seen } = clientAnswering(204, null);
    await expect(removeMember(http, 'org-1', 'user/2')).resolves.toBeUndefined();
    expect(seen).toEqual(['DELETE /v1/orgs/org-1/members/user%2F2']);
  });

  it('leaves through the caller’s own membership', async () => {
    const { http, seen } = clientAnswering(204, null);
    await expect(leaveOrg(http, 'org-1')).resolves.toBeUndefined();
    expect(seen).toEqual(['DELETE /v1/orgs/org-1/membership']);
  });

  it('rejects a response with a role it does not know', async () => {
    const { http } = clientAnswering(200, [{ ...MEMBER, role: 'emperor' }]);
    await expect(listMembers(http, 'org-1')).rejects.toBeInstanceOf(ApiResponseShapeError);
  });
});

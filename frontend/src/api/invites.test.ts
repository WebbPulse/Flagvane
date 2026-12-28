/**
 * Tests for the invite calls: their paths, bodies and boundary parsing.
 */

import { createApiClient, type ApiClient } from '@webbpulse/api-client';
import { describe, expect, it } from 'vitest';

import { ApiResponseShapeError } from './flagvane';
import {
  acceptInvite,
  createInvite,
  inviteCreateSchema,
  listInvites,
  resendInvite,
  revokeInvite,
} from './invites';

/** The invite the fake server answers with. */
const INVITE = {
  invite_id: 'invite/1',
  email: 'grace@example.com',
  role: 'member',
  invited_by: 'user-1',
  created_at: '2026-12-09T12:00:00Z',
  expires_at: '2026-12-16T12:00:00Z',
  expired: false,
};

/**
 * Builds a client over a fake server answering every request the same way.
 *
 * @param status - The status to answer with.
 * @param body - The JSON body, or null for none.
 * @returns The client and the requests it sent, as method, path with query and body.
 */
function clientAnswering(status: number, body: unknown): { http: ApiClient; seen: string[] } {
  const seen: string[] = [];
  const http = createApiClient({
    baseUrl: 'https://api.test',
    probePath: null,
    retries: 0,
    fetch: async (input, init) => {
      const request = new Request(input, init);
      const { pathname, search } = new URL(request.url);
      seen.push(`${request.method} ${pathname}${search} ${await request.text()}`.trim());
      return new Response(body === null ? null : JSON.stringify(body), {
        status,
        headers: { 'content-type': 'application/json' },
      });
    },
  });
  return { http, seen };
}

describe('the invite calls', () => {
  it('lists the pending invites', async () => {
    const { http, seen } = clientAnswering(200, [INVITE]);
    await expect(listInvites(http, 'org-1')).resolves.toEqual([INVITE]);
    expect(seen).toEqual(['GET /v1/orgs/org-1/invites']);
  });

  it('sends the address and the role', async () => {
    const sent = { ...INVITE, email_sent: true };
    const { http, seen } = clientAnswering(201, sent);
    await expect(createInvite(http, 'org-1', INVITE.email, 'member')).resolves.toEqual(sent);
    expect(seen).toEqual([
      'POST /v1/orgs/org-1/invites {"email":"grace@example.com","role":"member"}',
    ]);
  });

  it('resends to the encoded invite path and reports the mail', async () => {
    const { http, seen } = clientAnswering(200, { ...INVITE, email_sent: false });
    await expect(resendInvite(http, 'org-1', 'invite/1')).resolves.toMatchObject({
      email_sent: false,
    });
    expect(seen).toEqual(['POST /v1/orgs/org-1/invites/invite%2F1/resend']);
  });

  it('revokes at the encoded invite path', async () => {
    const { http, seen } = clientAnswering(204, null);
    await expect(revokeInvite(http, 'org-1', 'invite/1')).resolves.toBeUndefined();
    expect(seen).toEqual(['POST /v1/orgs/org-1/invites/invite%2F1/revoke']);
  });

  it('accepts with the token in the body and never in the path', async () => {
    const { http, seen } = clientAnswering(200, {
      org_id: '01JH0000000000000000000000',
      slug: 'acme',
      name: 'Acme',
      status: 'active',
      role: 'viewer',
    });
    await expect(acceptInvite(http, 'org.invite.secret')).resolves.toMatchObject({
      name: 'Acme',
      role: 'viewer',
    });
    expect(seen).toEqual(['POST /me/invites/accept {"token":"org.invite.secret"}']);
  });

  it('rejects a list with an invite it cannot read', async () => {
    const { http } = clientAnswering(200, [{ ...INVITE, role: 'emperor' }]);
    await expect(listInvites(http, 'org-1')).rejects.toBeInstanceOf(ApiResponseShapeError);
  });
});

describe('inviteCreateSchema', () => {
  it('trims the address', () => {
    expect(inviteCreateSchema.parse({ email: ' grace@example.com ', role: 'admin' })).toEqual({
      email: 'grace@example.com',
      role: 'admin',
    });
  });

  it.each(['', 'grace', 'grace@localhost', `${'a'.repeat(250)}@example.com`])(
    'refuses %j',
    (email) => {
      expect(inviteCreateSchema.safeParse({ email, role: 'member' }).success).toBe(false);
    },
  );
});

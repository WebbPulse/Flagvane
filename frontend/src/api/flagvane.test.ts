/**
 * Tests for the management API client: its paths, bodies and boundary parsing.
 */

import { createApiClient } from '@webbpulse/api-client';
import { describe, expect, it, vi } from 'vitest';

import {
  DEFAULT_TARGETING,
  FAKE_ORG_ID,
  fakeFlag,
  fakeOrg,
  fakeProject,
} from '../testing/fake-api';
import { ApiResponseShapeError, createFlagvaneApi, listAll } from './flagvane';

/** One request the fake server saw. */
interface SeenRequest {
  /** The method. */
  method: string;
  /** The full URL. */
  url: string;
  /** The parsed JSON body, if any. */
  body: unknown;
  /** The authorization header, if any. */
  authorization: string | null;
}

/**
 * Builds the API over a fake server answering every request with one body.
 *
 * @param answer - The JSON body to answer with.
 * @param status - The status to answer with.
 * @returns The API and the requests it sent.
 */
function apiAnswering(answer: unknown, status = 200) {
  const seen: SeenRequest[] = [];
  const fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const request = new Request(input, init);
    return request.text().then((text) => {
      seen.push({
        method: request.method,
        url: request.url,
        body: text === '' ? undefined : JSON.parse(text),
        authorization: request.headers.get('authorization'),
      });
      return new Response(JSON.stringify(answer), {
        status,
        headers: { 'content-type': 'application/json' },
      });
    });
  });
  const client = createApiClient({
    baseUrl: 'https://api.test',
    fetch,
    probePath: null,
    retries: 0,
    shareReads: false,
    auth: { getAccessToken: () => 'token-1', refresh: () => Promise.resolve('token-1') },
  });
  return { api: createFlagvaneApi(client), seen };
}

describe('createFlagvaneApi', () => {
  it('lists projects under the org with paging and the bearer token', async () => {
    const { api, seen } = apiAnswering({ items: [fakeProject('web', 'Web app')], cursor: 'next' });

    const page = await api.listProjects('org-1', {
      cursor: 'abc',
      limit: 10,
      includeArchived: true,
    });

    expect(page).toEqual({ items: [fakeProject('web', 'Web app')], cursor: 'next' });
    expect(seen).toHaveLength(1);
    const url = new URL(seen[0]?.url ?? '');
    expect(url.pathname).toBe('/v1/orgs/org-1/projects');
    expect(Object.fromEntries(url.searchParams)).toEqual({
      cursor: 'abc',
      limit: '10',
      include_archived: 'true',
    });
    expect(seen[0]?.authorization).toBe('Bearer token-1');
  });

  it('encodes path segments', async () => {
    const { api, seen } = apiAnswering(fakeFlag('web', 'a.b', 'A'));

    await api.getFlag('org/1', 'web', 'a.b');

    expect(new URL(seen[0]?.url ?? '').pathname).toBe('/v1/orgs/org%2F1/projects/web/flags/a.b');
  });

  it('archives a flag with the version it replaces', async () => {
    const archived = { ...fakeFlag('web', 'dark', 'Dark'), archived: true };
    const { api, seen } = apiAnswering(archived);

    expect(await api.archiveFlag('org-1', 'web', 'dark', 3)).toEqual(archived);
    expect(seen[0]).toMatchObject({
      method: 'POST',
      url: 'https://api.test/v1/orgs/org-1/projects/web/flags/dark/archive',
      body: { version: 3 },
    });
  });

  it('puts a flag environment configuration', async () => {
    const saved = {
      project_key: 'web',
      environment_key: 'prod',
      flag_key: 'dark',
      on: true,
      targeting: DEFAULT_TARGETING,
      version: 1,
      updated_at: '2026-12-09T12:00:00+00:00',
    };
    const { api, seen } = apiAnswering(saved);

    const body = { version: 0, on: true, targeting: DEFAULT_TARGETING };
    expect(await api.putFlagEnvironment('org-1', 'web', 'dark', 'prod', body)).toEqual(saved);
    expect(seen[0]).toMatchObject({
      method: 'PUT',
      url: 'https://api.test/v1/orgs/org-1/projects/web/flags/dark/environments/prod',
      body,
    });
  });

  it('lists the signed-in user’s orgs from /me/orgs with the bearer token', async () => {
    const { api, seen } = apiAnswering([
      { org_id: FAKE_ORG_ID, slug: 'acme', name: 'Acme', status: 'active', role: 'owner' },
    ]);

    expect(await api.listMyOrgs()).toEqual([fakeOrg(FAKE_ORG_ID, 'Acme')]);
    expect(seen).toEqual([
      {
        method: 'GET',
        url: 'https://api.test/me/orgs',
        body: undefined,
        authorization: 'Bearer token-1',
      },
    ]);
  });

  it('creates an org with POST /v1/orgs and returns its summary', async () => {
    const { api, seen } = apiAnswering(
      { org_id: FAKE_ORG_ID, slug: 'acme', name: 'Acme', status: 'pending', role: 'owner' },
      201,
    );

    expect(await api.createOrg({ name: 'Acme', slug: 'acme' })).toEqual({
      ...fakeOrg(FAKE_ORG_ID, 'Acme'),
      status: 'pending',
    });
    expect(seen).toEqual([
      {
        method: 'POST',
        url: 'https://api.test/v1/orgs',
        body: { name: 'Acme', slug: 'acme' },
        authorization: 'Bearer token-1',
      },
    ]);
  });

  it('refuses a created org that breaks the tenancy contract', async () => {
    const { api } = apiAnswering({ org_id: 'not-a-ulid' }, 201);

    await expect(api.createOrg({ name: 'Acme', slug: 'acme' })).rejects.toThrow();
  });

  it('refuses an org list that breaks the tenancy contract', async () => {
    const { api } = apiAnswering([{ org_id: 'not-a-ulid' }]);

    await expect(api.listMyOrgs()).rejects.toThrow();
  });

  it('refuses a response that does not match the schema', async () => {
    const { api } = apiAnswering({ items: [{ key: 'web' }], cursor: null });

    await expect(api.listProjects('org-1')).rejects.toBeInstanceOf(ApiResponseShapeError);
  });

  it('reads an org’s billing from /v1/orgs/{org}/billing in camel case', async () => {
    const { api, seen } = apiAnswering({
      state: 'entitled',
      status: null,
      plan: {
        lookup_key: 'flag_free_monthly',
        name: 'Free',
        features: [],
        limits: [{ meter: 'flag.evaluations', kind: 'hard', included: 1000000 }],
        is_free: true,
      },
      quantity: 0,
      trial_end: null,
      current_period_end: null,
      grace_ends_at: null,
      source: 'stripe',
      usage: [],
    });

    const summary = await api.getBilling(FAKE_ORG_ID);

    expect(new URL(seen[0]?.url ?? '').pathname).toBe(`/v1/orgs/${FAKE_ORG_ID}/billing`);
    expect(summary.plan).toMatchObject({ lookupKey: 'flag_free_monthly', isFree: true });
    expect(summary.state).toBe('entitled');
  });

  it('refuses a billing summary that breaks the billing contract', async () => {
    const { api } = apiAnswering({ state: 'paid' });

    await expect(api.getBilling(FAKE_ORG_ID)).rejects.toThrow();
  });

  it('starts Checkout for a plan and returns the Stripe URL', async () => {
    const { api, seen } = apiAnswering({ url: 'https://checkout.stripe.com/c/1' });

    const url = await api.createCheckoutSession(FAKE_ORG_ID, 'flag_pro_monthly');

    expect(url).toBe('https://checkout.stripe.com/c/1');
    expect(seen[0]?.method).toBe('POST');
    expect(new URL(seen[0]?.url ?? '').pathname).toBe(
      `/v1/orgs/${FAKE_ORG_ID}/billing/checkout-session`,
    );
    expect(seen[0]?.body).toEqual({ lookup_key: 'flag_pro_monthly' });
  });

  it('opens the customer portal and returns the Stripe URL', async () => {
    const { api, seen } = apiAnswering({ url: 'https://billing.stripe.com/p/1' });

    const url = await api.createPortalSession(FAKE_ORG_ID);

    expect(url).toBe('https://billing.stripe.com/p/1');
    expect(seen[0]?.method).toBe('POST');
    expect(new URL(seen[0]?.url ?? '').pathname).toBe(
      `/v1/orgs/${FAKE_ORG_ID}/billing/portal-session`,
    );
  });

  it('refuses a session URL that is not https', async () => {
    const { api } = apiAnswering({ url: 'http://evil.test/' });

    await expect(api.createCheckoutSession(FAKE_ORG_ID, 'flag_pro_monthly')).rejects.toThrow();
    await expect(api.createPortalSession(FAKE_ORG_ID)).rejects.toThrow();
  });

  it('rejects with the API error for a failed request', async () => {
    const { api } = apiAnswering({ detail: 'Not found.' }, 404);

    await expect(api.getProject('org-1', 'web')).rejects.toMatchObject({ status: 404 });
  });
});

describe('listAll', () => {
  it('follows the cursor until it runs out', async () => {
    const fetchPage = vi.fn((cursor: string | undefined) =>
      Promise.resolve(
        cursor === undefined ? { items: [1, 2], cursor: 'b' } : { items: [3], cursor: null },
      ),
    );

    expect(await listAll(fetchPage)).toEqual([1, 2, 3]);
    expect(fetchPage).toHaveBeenCalledTimes(2);
  });

  it('stops at the page limit', async () => {
    const fetchPage = vi.fn(() => Promise.resolve({ items: [1], cursor: 'again' }));

    expect(await listAll(fetchPage, 3)).toEqual([1, 1, 1]);
  });
});

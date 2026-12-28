/**
 * Tests for the management API client: its paths, bodies and boundary parsing.
 */

import { createApiClient } from '@webbpulse/api-client';
import { describe, expect, it, vi } from 'vitest';

import {
  DEFAULT_TARGETING,
  FAKE_ORG_ID,
  FAKE_SERVER_SDK_SECRET,
  fakeFlag,
  fakeOrg,
  fakeProject,
  fakeSdkKey,
} from '../testing/fake-api';
import {
  ApiResponseShapeError,
  createFlagvaneApi,
  infinitePageFetcher,
  pageFetcher,
} from './flagvane';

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

  it('asks the flag list for archived flags only', async () => {
    const { api, seen } = apiAnswering({ items: [], cursor: null });

    await api.listFlags('org-1', 'web', { archived: 'only' });

    const url = new URL(seen[0]?.url ?? '');
    expect(url.pathname).toBe('/v1/orgs/org-1/projects/web/flags');
    expect(Object.fromEntries(url.searchParams)).toEqual({ archived: 'only' });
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

  it('refuses a response that does not match the schema', async () => {
    const { api } = apiAnswering({ items: [{ key: 'web' }], cursor: null });

    await expect(api.listProjects('org-1')).rejects.toBeInstanceOf(ApiResponseShapeError);
  });

  it('rejects with the API error for a failed request', async () => {
    const { api } = apiAnswering({ detail: 'Not found.' }, 404);

    await expect(api.getProject('org-1', 'web')).rejects.toMatchObject({ status: 404 });
  });
});

/** The id of the SDK key the SDK key tests read. */
const KEY_ID = 'a'.repeat(32);

/** The SDK key the SDK key tests read. */
const SDK_KEY = fakeSdkKey('web', 'prod', KEY_ID);

/** The SDK key routes' collection path. */
const SDK_KEYS_URL = 'https://api.test/v1/orgs/org-1/projects/web/environments/prod/sdk-keys';

describe('createFlagvaneApi SDK keys', () => {
  it('mints a key and returns the secret apart from the listable key', async () => {
    const { api, seen } = apiAnswering({ ...SDK_KEY, secret: FAKE_SERVER_SDK_SECRET }, 201);

    const minted = await api.mintSdkKey('org-1', 'web', 'prod', {
      kind: 'server',
      name: 'Backend',
    });

    expect(minted).toEqual({ sdk_key: SDK_KEY, secret: FAKE_SERVER_SDK_SECRET });
    expect(minted.sdk_key).not.toHaveProperty('secret');
    expect(seen).toEqual([
      {
        method: 'POST',
        url: SDK_KEYS_URL,
        body: { kind: 'server', name: 'Backend' },
        authorization: 'Bearer token-1',
      },
    ]);
  });

  it('refuses a minted key without its secret', async () => {
    const { api } = apiAnswering(SDK_KEY, 201);

    await expect(
      api.mintSdkKey('org-1', 'web', 'prod', { kind: 'server', name: 'Backend' }),
    ).rejects.toBeInstanceOf(ApiResponseShapeError);
  });

  it('keeps the secret out of the shape error of a malformed minted key', async () => {
    const { api } = apiAnswering({ ...SDK_KEY, kind: 'admin', secret: FAKE_SERVER_SDK_SECRET });

    const error: unknown = await api
      .mintSdkKey('org-1', 'web', 'prod', { kind: 'server', name: 'Backend' })
      .catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiResponseShapeError);
    expect(String(error)).not.toContain(FAKE_SERVER_SDK_SECRET);
  });

  it('rejects with the API error when minting is refused', async () => {
    const { api } = apiAnswering({ detail: 'Too many keys.' }, 422);

    await expect(
      api.mintSdkKey('org-1', 'web', 'prod', { kind: 'client', name: 'Web' }),
    ).rejects.toMatchObject({ status: 422 });
  });

  it('lists keys with paging and strips a secret the list should never carry', async () => {
    const { api, seen } = apiAnswering({
      items: [{ ...SDK_KEY, secret: FAKE_SERVER_SDK_SECRET }],
      cursor: KEY_ID,
    });

    const page = await api.listSdkKeys('org-1', 'web', 'prod', {
      cursor: 'b'.repeat(32),
      limit: 5,
    });

    expect(page).toEqual({ items: [SDK_KEY], cursor: KEY_ID });
    expect(JSON.stringify(page)).not.toContain(FAKE_SERVER_SDK_SECRET);
    const url = new URL(seen[0]?.url ?? '');
    expect(`${url.origin}${url.pathname}`).toBe(SDK_KEYS_URL);
    expect(Object.fromEntries(url.searchParams)).toEqual({ cursor: 'b'.repeat(32), limit: '5' });
    expect(seen[0]?.method).toBe('GET');
  });

  it('refuses a listed key with a malformed id', async () => {
    const { api } = apiAnswering({ items: [{ ...SDK_KEY, id: 'not-hex' }], cursor: null });

    await expect(api.listSdkKeys('org-1', 'web', 'prod')).rejects.toBeInstanceOf(
      ApiResponseShapeError,
    );
  });

  it('revokes a key by id with an empty POST', async () => {
    const revoked = { ...SDK_KEY, revoked_at: '2026-12-10T08:00:00+00:00' };
    const { api, seen } = apiAnswering(revoked);

    expect(await api.revokeSdkKey('org-1', 'web', 'prod', KEY_ID)).toEqual(revoked);
    expect(seen[0]).toMatchObject({
      method: 'POST',
      url: `${SDK_KEYS_URL}/${KEY_ID}/revoke`,
      body: undefined,
    });
  });

  it('refuses a revoked key that does not match the schema', async () => {
    const { api } = apiAnswering({ ...SDK_KEY, revoked_at: 'yesterday' });

    await expect(api.revokeSdkKey('org-1', 'web', 'prod', KEY_ID)).rejects.toBeInstanceOf(
      ApiResponseShapeError,
    );
  });

  it('rejects with the API error for an unknown key', async () => {
    const { api } = apiAnswering({ detail: 'Not found.' }, 404);

    await expect(api.revokeSdkKey('org-1', 'web', 'prod', KEY_ID)).rejects.toMatchObject({
      status: 404,
    });
  });
});

/** An evaluation result served by a targeting rule. */
const EVALUATION = {
  flag_key: 'dark',
  value: true,
  variation_index: 0,
  reason: 'TARGETING_MATCH',
  rule_id: 'rule-1',
  error_code: null,
  prerequisite_key: null,
  flag_version: 4,
};

describe('createFlagvaneApi evaluate', () => {
  it('posts the flag key and context to the environment evaluate route', async () => {
    const { api, seen } = apiAnswering(EVALUATION);
    const body = { flag_key: 'dark', context: { kind: 'user', key: 'user-1' } };

    expect(await api.evaluate('org-1', 'web', 'prod', body)).toEqual(EVALUATION);
    expect(seen).toEqual([
      {
        method: 'POST',
        url: 'https://api.test/v1/orgs/org-1/projects/web/environments/prod/evaluate',
        body,
        authorization: 'Bearer token-1',
      },
    ]);
  });

  it('accepts an error result that serves no variation', async () => {
    const failed = {
      ...EVALUATION,
      value: null,
      variation_index: null,
      reason: 'ERROR',
      rule_id: null,
      error_code: 'INVALID_CONTEXT',
      flag_version: 0,
    };
    const { api } = apiAnswering(failed);

    expect(await api.evaluate('org-1', 'web', 'prod', { flag_key: 'dark', context: {} })).toEqual(
      failed,
    );
  });

  it('refuses a result with an unknown reason', async () => {
    const { api } = apiAnswering({ ...EVALUATION, reason: 'MAGIC' });

    await expect(
      api.evaluate('org-1', 'web', 'prod', { flag_key: 'dark', context: {} }),
    ).rejects.toBeInstanceOf(ApiResponseShapeError);
  });

  it('rejects with the API error for an archived flag', async () => {
    const { api } = apiAnswering({ detail: 'Not found.' }, 404);

    await expect(
      api.evaluate('org-1', 'web', 'prod', { flag_key: 'dark', context: {} }),
    ).rejects.toMatchObject({ status: 404 });
  });
});

describe('createFlagvaneApi deleteOrg', () => {
  it('deletes the org with DELETE /v1/orgs/{org} and returns the receipt', async () => {
    const { api, seen } = apiAnswering({
      org_id: FAKE_ORG_ID,
      shredded_at: '2026-12-09T12:00:00+00:00',
      unrecoverable_by: '2027-01-08T12:00:00+00:00',
    });

    expect(await api.deleteOrg(FAKE_ORG_ID)).toEqual({
      orgId: FAKE_ORG_ID,
      shreddedAt: '2026-12-09T12:00:00+00:00',
      unrecoverableBy: '2027-01-08T12:00:00+00:00',
    });
    expect(seen).toEqual([
      {
        method: 'DELETE',
        url: `https://api.test/v1/orgs/${FAKE_ORG_ID}`,
        body: undefined,
        authorization: 'Bearer token-1',
      },
    ]);
  });

  it('refuses a receipt that breaks the tenancy contract', async () => {
    const { api } = apiAnswering({ org_id: 'not-a-ulid' });

    await expect(api.deleteOrg(FAKE_ORG_ID)).rejects.toBeInstanceOf(ApiResponseShapeError);
  });

  it('rejects with the API error when the role cannot delete the org', async () => {
    const { api } = apiAnswering({ detail: 'Forbidden.' }, 403);

    await expect(api.deleteOrg(FAKE_ORG_ID)).rejects.toMatchObject({ status: 403 });
  });
});

describe('pageFetcher', () => {
  it('reads page one without a cursor and maps the next cursor', async () => {
    const list = vi.fn(() => Promise.resolve({ items: [1, 2], cursor: 'b' }));
    const { signal } = new AbortController();

    expect(await pageFetcher(list)(undefined, { signal })).toEqual({
      items: [1, 2],
      nextCursor: 'b',
    });
    expect(list).toHaveBeenCalledWith({ signal });
  });

  it('passes the cursor of a later page and ends on a null cursor', async () => {
    const list = vi.fn(() => Promise.resolve({ items: [3], cursor: null }));
    const { signal } = new AbortController();

    expect(await pageFetcher(list)('b', { signal })).toEqual({ items: [3], nextCursor: null });
    expect(list).toHaveBeenCalledWith({ cursor: 'b', signal });
  });
});

describe('infinitePageFetcher', () => {
  it('passes the cursor on and reports a total the API does not give as unknown', async () => {
    const list = vi.fn(() => Promise.resolve({ items: [3], cursor: 'c' }));
    const { signal } = new AbortController();

    expect(await infinitePageFetcher(list)('b', { signal })).toEqual({
      items: [3],
      next_cursor: 'c',
      total: null,
      total_is_lower_bound: false,
    });
    expect(list).toHaveBeenCalledWith({ cursor: 'b', signal });
  });
});

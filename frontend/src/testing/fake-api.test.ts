/**
 * Tests for the in-memory management API's SDK key, evaluation and org
 * deletion calls, which page tests build on.
 */

import { describe, expect, it } from 'vitest';

import {
  FAKE_CLIENT_SDK_SECRET,
  FAKE_ORG_ID,
  FAKE_SERVER_SDK_SECRET,
  FakeFlagvaneApi,
  fakeEnvironment,
  fakeFlag,
  fakeOrg,
  fakeProject,
} from './fake-api';

/**
 * Builds a fake holding one project with a `prod` environment and a `dark` flag.
 *
 * @returns The fake.
 */
function seeded(): FakeFlagvaneApi {
  return new FakeFlagvaneApi().seed(
    fakeProject('web', 'Web'),
    [fakeEnvironment('web', 'prod', 'Production')],
    [fakeFlag('web', 'dark', 'Dark mode')],
  );
}

describe('FakeFlagvaneApi SDK keys', () => {
  it('mints placeholder secrets and lists the keys without them', async () => {
    const api = seeded();

    const server = await api.mintSdkKey(FAKE_ORG_ID, 'web', 'prod', {
      kind: 'server',
      name: 'Backend',
    });
    const client = await api.mintSdkKey(FAKE_ORG_ID, 'web', 'prod', {
      kind: 'client',
      name: 'Web',
    });
    const page = await api.listSdkKeys(FAKE_ORG_ID, 'web', 'prod');

    expect(server.secret).toBe(FAKE_SERVER_SDK_SECRET);
    expect(client.secret).toBe(FAKE_CLIENT_SDK_SECRET);
    expect(page.items).toEqual([server.sdk_key, client.sdk_key]);
    expect(JSON.stringify(page)).not.toContain('EXAMPLE');
  });

  it('revokes a key once and keeps it listed', async () => {
    const api = seeded();
    const { sdk_key } = await api.mintSdkKey(FAKE_ORG_ID, 'web', 'prod', {
      kind: 'server',
      name: 'Backend',
    });

    const revoked = await api.revokeSdkKey(FAKE_ORG_ID, 'web', 'prod', sdk_key.id);

    expect(revoked.revoked_at).not.toBeNull();
    expect(await api.revokeSdkKey(FAKE_ORG_ID, 'web', 'prod', sdk_key.id)).toEqual(revoked);
    expect((await api.listSdkKeys(FAKE_ORG_ID, 'web', 'prod')).items).toEqual([revoked]);
  });

  it('refuses to mint in an unknown environment or a lapsed org', async () => {
    const api = seeded();

    await expect(
      api.mintSdkKey(FAKE_ORG_ID, 'web', 'qa', { kind: 'server', name: 'Backend' }),
    ).rejects.toMatchObject({ status: 404 });
    api.lapsed = true;
    await expect(
      api.mintSdkKey(FAKE_ORG_ID, 'web', 'prod', { kind: 'server', name: 'Backend' }),
    ).rejects.toMatchObject({ status: 402 });
  });
});

describe('FakeFlagvaneApi evaluate', () => {
  it('serves the default on variation, or the evaluation a test sets', async () => {
    const api = seeded();
    const body = { flag_key: 'dark', context: { kind: 'user', key: 'user-1' } };

    expect(await api.evaluate(FAKE_ORG_ID, 'web', 'prod', body)).toMatchObject({
      value: true,
      variation_index: 0,
      reason: 'STATIC',
    });
    api.evaluation = {
      flag_key: 'dark',
      value: false,
      variation_index: 1,
      reason: 'TARGETING_MATCH',
      rule_id: 'rule-1',
      error_code: null,
      prerequisite_key: null,
      flag_version: 2,
    };
    expect(await api.evaluate(FAKE_ORG_ID, 'web', 'prod', body)).toBe(api.evaluation);
  });

  it('rejects an unknown flag', async () => {
    await expect(
      seeded().evaluate(FAKE_ORG_ID, 'web', 'prod', { flag_key: 'nope', context: {} }),
    ).rejects.toMatchObject({ status: 404 });
  });
});

describe('FakeFlagvaneApi deleteOrg', () => {
  it('removes the org and answers its receipt', async () => {
    const api = seeded().seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme'));

    const receipt = await api.deleteOrg(FAKE_ORG_ID);

    expect(receipt.orgId).toBe(FAKE_ORG_ID);
    expect(api.orgs).toEqual([]);
    expect(api.deletedOrgs).toEqual([FAKE_ORG_ID]);
    await expect(api.deleteOrg(FAKE_ORG_ID)).rejects.toMatchObject({ status: 404 });
  });
});

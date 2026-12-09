/**
 * Tests for the OpenFeature web provider through the real `@openfeature/web-sdk`.
 */

import { readFileSync } from 'node:fs';

import { ErrorCode, OpenFeature, ProviderStatus } from '@openfeature/web-sdk';
import { afterEach, describe, expect, it } from 'vitest';

import { FlagvaneClient, type FetchResponse } from './index.js';
import { FlagvaneWebProvider, toFlagvaneContext } from './openfeature.js';

const SNAPSHOT = readFileSync(
  new URL('../../../spec/snapshot/examples/client.json', import.meta.url),
  'utf8',
);

/**
 * Creates a quiet client that is served the client-key example snapshot.
 *
 * @returns The client.
 */
function flagvane(): FlagvaneClient {
  const silent = (): void => undefined;
  return new FlagvaneClient({
    sdkKey: 'client-key',
    baseUrl: 'https://config.test',
    fetch: () => {
      const response: FetchResponse = {
        status: 200,
        headers: { get: () => null },
        text: () => Promise.resolve(SNAPSHOT),
      };
      return Promise.resolve(response);
    },
    logger: { debug: silent, info: silent, warn: silent },
  });
}

describe('FlagvaneWebProvider', () => {
  afterEach(async () => {
    await OpenFeature.clearProviders();
  });

  it('resolves synchronously against the static context', async () => {
    await OpenFeature.setProviderAndWait(new FlagvaneWebProvider(flagvane()), {
      targetingKey: 'user-vip',
      plan: 'pro',
    });
    const client = OpenFeature.getClient();
    expect(client.providerStatus).toBe(ProviderStatus.READY);
    expect(client.getStringValue('banner-text', '')).toBe('Welcome back, VIP');
    expect(client.getBooleanDetails('new-checkout', false)).toMatchObject({
      value: true,
      variant: '1',
      reason: 'TARGETING_MATCH',
      flagMetadata: { rule_id: 'beta-users' },
    });
    expect(client.getNumberValue('max-items', 0)).toBe(10);
    expect(client.getObjectValue('checkout-layout', {})).toEqual({ columns: 2, theme: 'dark' });
  });

  it('does not see server-only flags in a client-key snapshot', async () => {
    await OpenFeature.setProviderAndWait(new FlagvaneWebProvider(flagvane()), {
      targetingKey: 'u',
    });
    expect(OpenFeature.getClient().getBooleanDetails('internal-tools', false)).toMatchObject({
      value: false,
      reason: 'ERROR',
      errorCode: ErrorCode.FLAG_NOT_FOUND,
    });
  });
});

describe('toFlagvaneContext', () => {
  it('converts a single-kind context, writing dates as ISO 8601', () => {
    expect(
      toFlagvaneContext({
        targetingKey: 'org-1',
        kind: 'org',
        founded: new Date('2020-02-03T04:05:06Z'),
        tags: ['a', 1],
        address: { city: 'Leeds' },
      }),
    ).toEqual({
      kind: 'org',
      targetingKey: 'org-1',
      attributes: {
        founded: '2020-02-03T04:05:06.000Z',
        tags: ['a', 1],
        address: { city: 'Leeds' },
      },
    });
  });

  it('converts a multi-kind context from its object attributes', () => {
    expect(
      toFlagvaneContext({
        kind: 'multi',
        user: { targetingKey: 'u-1', plan: 'pro' },
        org: { targetingKey: 'o-1' },
        ignored: 'scalar',
      }),
    ).toEqual({
      kind: 'multi',
      contexts: {
        user: { targetingKey: 'u-1', attributes: { plan: 'pro' } },
        org: { targetingKey: 'o-1', attributes: {} },
      },
    });
  });
});

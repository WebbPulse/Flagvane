/**
 * Tests for the OpenFeature server provider through the real `@openfeature/server-sdk`.
 */

import { readFileSync } from 'node:fs';

import { ErrorCode, OpenFeature, ProviderStatus } from '@openfeature/server-sdk';
import { afterEach, describe, expect, it } from 'vitest';

import { FlagvaneClient, type Fetch, type FetchResponse } from './index.js';
import { FlagvaneServerProvider, PROVIDER_NAME } from './openfeature.js';

const SNAPSHOT = readFileSync(
  new URL('../../../spec/snapshot/examples/server.json', import.meta.url),
  'utf8',
);

/**
 * Builds a fetch that serves one response for every poll.
 *
 * @param status - The HTTP status.
 * @param body - The body.
 * @returns The fetch.
 */
function serving(status: number, body = ''): Fetch {
  return () => {
    const response: FetchResponse = {
      status,
      headers: { get: () => null },
      text: () => Promise.resolve(body),
    };
    return Promise.resolve(response);
  };
}

/** What an SDK says when it refuses the pattern in {@link refusing}. */
const REFUSAL = 'matches pattern "(a+)+" is outside the portable dialect or too slow to search';

/**
 * Adds a rule holding a refused `matches` pattern to the `banner-text` flag of a snapshot.
 *
 * @param snapshot - The snapshot document.
 * @returns The changed document.
 */
function refusing(snapshot: string): string {
  const rule =
    '{"id":"slow","variation":1,"clauses":[{"attribute":"email","op":"matches","values":["(a+)+"]}]}';
  return snapshot.replace('"key": "banner-text",', `"key": "banner-text", "rules": [${rule}],`);
}

/**
 * Creates a quiet client against an injected fetch.
 *
 * @param fetch - How the client fetches the snapshot.
 * @returns The client.
 */
function flagvane(fetch: Fetch): FlagvaneClient {
  const silent = (): void => undefined;
  return new FlagvaneClient({
    sdkKey: 'srv-key',
    baseUrl: 'https://config.test',
    fetch,
    logger: { debug: silent, info: silent, warn: silent },
  });
}

describe('FlagvaneServerProvider', () => {
  afterEach(async () => {
    await OpenFeature.clearProviders();
  });

  it('becomes ready once the first snapshot loads and resolves every type', async () => {
    await OpenFeature.setProviderAndWait(
      new FlagvaneServerProvider(flagvane(serving(200, SNAPSHOT))),
    );
    const client = OpenFeature.getClient();
    expect(client.providerStatus).toBe(ProviderStatus.READY);
    expect(client.metadata.providerMetadata.name).toBe(PROVIDER_NAME);
    expect(await client.getBooleanValue('new-checkout', false, { targetingKey: 'user-in' })).toBe(
      true,
    );
    expect(await client.getStringValue('banner-text', '', { targetingKey: 'user-vip' })).toBe(
      'Welcome back, VIP',
    );
    expect(
      await client.getNumberValue('max-items', 0, {
        kind: 'multi',
        user: { targetingKey: 'u' },
        org: { targetingKey: 'o', seats: 100 },
      }),
    ).toBe(25.5);
    expect(await client.getObjectValue('checkout-layout', {}, { targetingKey: 'user-in' })).toEqual(
      { columns: 2, theme: 'dark' },
    );
  });

  it('reports the variant, reason and rule id', async () => {
    await OpenFeature.setProviderAndWait(
      new FlagvaneServerProvider(flagvane(serving(200, SNAPSHOT))),
    );
    const details = await OpenFeature.getClient().getBooleanDetails('internal-tools', false, {
      targetingKey: 'staff-1',
      email: 'a@example.com',
      signedUpAt: new Date('2026-01-01T00:00:00Z'),
    });
    expect(details).toMatchObject({
      value: true,
      variant: '1',
      reason: 'TARGETING_MATCH',
      flagMetadata: { rule_id: 'staff' },
    });
    expect(details.errorCode).toBeUndefined();
  });

  it.each([
    ['a missing flag', 'no-such-flag', ErrorCode.FLAG_NOT_FOUND],
    ['a value of another type', 'banner-text', ErrorCode.TYPE_MISMATCH],
  ])('resolves the default with an error code for %s', async (_name, flagKey, errorCode) => {
    await OpenFeature.setProviderAndWait(
      new FlagvaneServerProvider(flagvane(serving(200, SNAPSHOT))),
    );
    const details = await OpenFeature.getClient().getBooleanDetails(flagKey, true);
    expect(details).toMatchObject({ value: true, reason: 'ERROR', errorCode });
  });

  it('names a refused pattern in the error message', async () => {
    await OpenFeature.setProviderAndWait(
      new FlagvaneServerProvider(flagvane(serving(200, refusing(SNAPSHOT)))),
    );
    const details = await OpenFeature.getClient().getStringDetails('banner-text', 'none', {
      targetingKey: 'user-1',
      email: 'aaa',
    });
    expect(details).toMatchObject({ value: 'none', reason: 'ERROR', errorMessage: REFUSAL });
  });

  it('resolves the object default when the served value is of another kind', async () => {
    await OpenFeature.setProviderAndWait(
      new FlagvaneServerProvider(flagvane(serving(200, SNAPSHOT))),
    );
    const details = await OpenFeature.getClient().getObjectDetails('checkout-layout', [1], {
      targetingKey: 'user-in',
    });
    expect(details).toMatchObject({
      value: [1],
      reason: 'ERROR',
      errorCode: ErrorCode.TYPE_MISMATCH,
    });
  });

  it('resolves defaults with PROVIDER_NOT_READY when the service is unavailable', async () => {
    await OpenFeature.setProviderAndWait(new FlagvaneServerProvider(flagvane(serving(503))));
    const details = await OpenFeature.getClient().getStringDetails('banner-text', 'fallback');
    expect(details).toMatchObject({
      value: 'fallback',
      reason: 'ERROR',
      errorCode: ErrorCode.PROVIDER_NOT_READY,
    });
  });

  it('closes the client when OpenFeature shuts down', async () => {
    let polls = 0;
    const counting: Fetch = (url, init) => {
      polls += 1;
      return serving(200, SNAPSHOT)(url, init);
    };
    const client = flagvane(counting);
    await OpenFeature.setProviderAndWait(new FlagvaneServerProvider(client));
    await OpenFeature.close();
    expect(polls).toBe(1);
    expect(client.booleanValue('new-checkout', false, { targetingKey: 'user-in' })).toBe(true);
  });
});

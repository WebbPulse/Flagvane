/**
 * Tests for the React bindings, rendered with Testing Library against a client fed by an injected
 * fetch.
 *
 * @vitest-environment jsdom
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { createElement, StrictMode, type ReactElement, type ReactNode } from 'react';
import { afterEach, describe, expect, it } from 'vitest';

import { FlagvaneClient, type Fetch, type Logger } from './index.js';
import { FlagvaneProvider, useFlag, useFlagDetails, useFlagvaneClient } from './react.js';

const CLIENT_SNAPSHOT = readFileSync(
  join(import.meta.dirname, '../../../spec/snapshot/examples/client.json'),
  'utf8',
);
const VIP = { targetingKey: 'user-vip' };
const PRO = { targetingKey: 'user-pro', attributes: { plan: 'pro' } };
const SILENT: Logger = { debug: () => undefined, info: () => undefined, warn: () => undefined };

/**
 * A config service stand-in whose served snapshot the test can swap.
 */
class SwitchableConfig {
  body: string | null = CLIENT_SNAPSHOT;

  /**
   * Serves the current snapshot, or a 503 while `body` is `null`.
   */
  readonly fetch: Fetch = () => {
    const body = this.body;
    return Promise.resolve({
      status: body === null ? 503 : 200,
      headers: { get: () => null },
      text: () => Promise.resolve(body ?? ''),
    });
  };
}

const clients: FlagvaneClient[] = [];

/**
 * Creates a client against a switchable config and closes it after the test.
 *
 * @param config - The config stand-in.
 * @returns The client.
 */
function clientFor(config: SwitchableConfig): FlagvaneClient {
  const created = new FlagvaneClient({
    sdkKey: 'cli-test-key',
    baseUrl: 'https://config.example.test',
    pollIntervalMs: 10,
    fetch: config.fetch,
    logger: SILENT,
  });
  clients.push(created);
  return created;
}

/**
 * Builds a wrapper that provides a client to the rendered hook.
 *
 * @param client - The client to provide.
 * @returns The wrapper component.
 */
function providing(client: FlagvaneClient): (props: { children: ReactNode }) => ReactElement {
  return ({ children }) =>
    createElement(StrictMode, null, createElement(FlagvaneProvider, { client }, children));
}

/**
 * Swaps the served snapshot for one with a new version and banner text.
 *
 * @param config - The config stand-in.
 * @param version - The new version.
 * @param banner - The new text of the VIP banner.
 */
function publish(config: SwitchableConfig, version: number, banner: string): void {
  config.body = CLIENT_SNAPSHOT.replace('"version": 42', `"version": ${version}`).replace(
    'Welcome back, VIP',
    banner,
  );
}

afterEach(async () => {
  cleanup();
  await Promise.all(clients.splice(0).map((created) => created.close()));
});

describe('useFlag', () => {
  it('returns the default until the first snapshot loads, then the served value', async () => {
    const config = new SwitchableConfig();
    const client = clientFor(config);
    const { result } = renderHook(() => useFlag('banner-text', 'none', VIP), {
      wrapper: providing(client),
    });
    expect(result.current).toBe('none');
    await waitFor(() => expect(result.current).toBe('Welcome back, VIP'));
  });

  it('evaluates boolean, string, number and JSON flags by the default type', async () => {
    const config = new SwitchableConfig();
    const client = clientFor(config);
    await client.waitUntilReady();
    const { result } = renderHook(
      () => ({
        boolean: useFlag('new-checkout', false, PRO),
        string: useFlag('banner-text', 'none', VIP),
        number: useFlag('max-items', 0),
        json: useFlag('checkout-layout', null, PRO),
      }),
      { wrapper: providing(client) },
    );
    expect(result.current).toEqual({
      boolean: true,
      string: 'Welcome back, VIP',
      number: 10,
      json: { columns: 2, theme: 'dark' },
    });
  });

  it('re-renders with the new value when a new snapshot loads', async () => {
    const config = new SwitchableConfig();
    const client = clientFor(config);
    await client.waitUntilReady();
    const { result } = renderHook(() => useFlag('banner-text', 'none', VIP), {
      wrapper: providing(client),
    });
    expect(result.current).toBe('Welcome back, VIP');
    await act(async () => {
      publish(config, 43, 'Hello again, VIP');
      await waitFor(() => expect(client.configVersion).toBe(43));
    });
    expect(result.current).toBe('Hello again, VIP');
  });

  it('stops listening to the client after unmount', async () => {
    const config = new SwitchableConfig();
    const client = clientFor(config);
    await client.waitUntilReady();
    let renders = 0;
    const { unmount } = renderHook(
      () => {
        renders += 1;
        return useFlag('banner-text', 'none', VIP);
      },
      { wrapper: providing(client) },
    );
    unmount();
    const rendersAtUnmount = renders;
    publish(config, 44, 'Unseen');
    await waitFor(() => expect(client.configVersion).toBe(44));
    expect(renders).toBe(rendersAtUnmount);
  });
});

describe('useFlagDetails', () => {
  it('reports how the value was decided', async () => {
    const config = new SwitchableConfig();
    const client = clientFor(config);
    await client.waitUntilReady();
    const { result } = renderHook(() => useFlagDetails('banner-text', 'none', VIP), {
      wrapper: providing(client),
    });
    expect(result.current).toEqual({
      flagKey: 'banner-text',
      value: 'Welcome back, VIP',
      variationIndex: 1,
      reason: 'TARGETING_MATCH',
      ruleId: null,
      errorCode: null,
    });
  });

  it('returns the default with TYPE_MISMATCH when the flag serves another type', async () => {
    const config = new SwitchableConfig();
    const client = clientFor(config);
    await client.waitUntilReady();
    const { result } = renderHook(() => useFlagDetails('banner-text', false, VIP), {
      wrapper: providing(client),
    });
    expect(result.current.value).toBe(false);
    expect(result.current.errorCode).toBe('TYPE_MISMATCH');
  });

  it('reports PROVIDER_NOT_READY before the first snapshot loads', () => {
    const config = new SwitchableConfig();
    config.body = null;
    const client = clientFor(config);
    const { result } = renderHook(() => useFlagDetails('max-items', 5), {
      wrapper: providing(client),
    });
    expect(result.current.value).toBe(5);
    expect(result.current.errorCode).toBe('PROVIDER_NOT_READY');
  });
});

describe('useFlagvaneClient', () => {
  it('returns the provided client', () => {
    const client = clientFor(new SwitchableConfig());
    const { result } = renderHook(() => useFlagvaneClient(), { wrapper: providing(client) });
    expect(result.current).toBe(client);
  });

  it('throws outside a FlagvaneProvider', () => {
    expect(() => renderHook(() => useFlag('banner-text', 'none'))).toThrow(
      'Flagvane hooks must be used inside a FlagvaneProvider',
    );
  });
});

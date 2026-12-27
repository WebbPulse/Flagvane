/**
 * Tests for FlagvaneClient against a local HTTP config service and an injected fetch.
 */

import { readFileSync } from 'node:fs';
import { createServer, type IncomingHttpHeaders, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import { gzipSync } from 'node:zlib';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  FlagvaneClient,
  VERSION,
  type Fetch,
  type FetchResponse,
  type FlagvaneClientOptions,
  type Logger,
} from './index.js';

const EXAMPLES = new URL('../../../spec/snapshot/examples/', import.meta.url);
const SERVER_SNAPSHOT = readFileSync(new URL('server.json', EXAMPLES), 'utf8');
const SDK_KEY = 'srv-test-key';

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
 * A response the test config service sends; `hang` never answers.
 */
type Reply =
  | {
      readonly status: number;
      readonly body?: string;
      readonly etag?: string;
      readonly gzip?: true;
      readonly snapshotUrl?: string;
    }
  | 'hang';

/**
 * A request the test config service received.
 */
interface Received {
  readonly method: string | undefined;
  readonly url: string | undefined;
  readonly headers: IncomingHttpHeaders;
}

/**
 * A local HTTP config service that answers with scripted replies, repeating the last one.
 */
class ConfigService {
  readonly received: Received[] = [];
  private readonly server: Server;
  private replies: Reply[] = [];

  /**
   * Creates the service; call `start` before use.
   */
  constructor() {
    this.server = createServer((request, response) => {
      this.received.push({ method: request.method, url: request.url, headers: request.headers });
      const reply = this.replies.length > 1 ? this.replies.shift() : this.replies[0];
      if (reply === undefined || reply === 'hang') {
        return;
      }
      const headers: Record<string, string> = { 'Content-Type': 'application/json' };
      if (reply.etag !== undefined) {
        headers['ETag'] = reply.etag;
      }
      if (reply.snapshotUrl !== undefined) {
        headers['Flagvane-Snapshot-URL'] = reply.snapshotUrl;
      }
      let body: string | Buffer = reply.body ?? '';
      if (reply.gzip === true) {
        headers['Content-Encoding'] = 'gzip';
        body = gzipSync(body);
      }
      response.writeHead(reply.status, headers);
      response.end(body);
    });
  }

  /**
   * Replaces the scripted replies.
   *
   * @param replies - Replies in order; the last one repeats.
   */
  reply(...replies: Reply[]): void {
    this.replies = replies;
  }

  /**
   * Starts listening on a free local port.
   *
   * @returns The service's base URL.
   */
  async start(): Promise<string> {
    await new Promise<void>((resolve) => this.server.listen(0, '127.0.0.1', resolve));
    const address: AddressInfo | string | null = this.server.address();
    if (address === null || typeof address === 'string') {
      throw new Error('the test server has no TCP address');
    }
    return `http://127.0.0.1:${address.port}`;
  }

  /**
   * Stops the service and drops open connections.
   *
   * @returns Resolves once the server closed.
   */
  async stop(): Promise<void> {
    this.server.closeAllConnections();
    await new Promise<void>((resolve) => this.server.close(() => resolve()));
  }
}

/**
 * A logger that records every message by level.
 */
class RecordingLogger implements Logger {
  readonly messages: { level: 'debug' | 'info' | 'warn'; message: string }[] = [];

  /**
   * Records a debug message.
   *
   * @param message - The message.
   */
  debug(message: string): void {
    this.messages.push({ level: 'debug', message });
  }

  /**
   * Records an info message.
   *
   * @param message - The message.
   */
  info(message: string): void {
    this.messages.push({ level: 'info', message });
  }

  /**
   * Records a warning.
   *
   * @param message - The message.
   */
  warn(message: string): void {
    this.messages.push({ level: 'warn', message });
  }

  /**
   * Lists the messages logged at one level.
   *
   * @param level - The level.
   * @returns The messages, oldest first.
   */
  at(level: 'debug' | 'info' | 'warn'): string[] {
    return this.messages.filter((entry) => entry.level === level).map((entry) => entry.message);
  }
}

/**
 * Waits until a condition holds, failing after two seconds.
 *
 * @param condition - The condition.
 * @returns Resolves once the condition holds.
 * @throws Error When the condition still fails after two seconds.
 */
async function until(condition: () => boolean): Promise<void> {
  const deadline = Date.now() + 2_000;
  while (!condition()) {
    if (Date.now() > deadline) {
      throw new Error('condition not met within 2 s');
    }
    await new Promise((resolve) => setTimeout(resolve, 5));
  }
}

describe('FlagvaneClient over HTTP', () => {
  let service: ConfigService;
  let baseUrl: string;
  let logger: RecordingLogger;
  const clients: FlagvaneClient[] = [];

  /**
   * Creates a client against the test service and closes it after the test.
   *
   * @param options - Settings overriding the test defaults.
   * @returns The client.
   */
  function client(options: Partial<FlagvaneClientOptions> = {}): FlagvaneClient {
    const created = new FlagvaneClient({ sdkKey: SDK_KEY, baseUrl, logger, ...options });
    clients.push(created);
    return created;
  }

  beforeEach(async () => {
    service = new ConfigService();
    baseUrl = await service.start();
    logger = new RecordingLogger();
  });

  afterEach(async () => {
    await Promise.all(clients.splice(0).map((created) => created.close()));
    await service.stop();
  });

  it('polls the config path with the SDK key, accept and user agent headers', async () => {
    service.reply({ status: 200, body: SERVER_SNAPSHOT, etag: '"v42"' });
    const flagvane = client({ baseUrl: `${baseUrl}/` });
    expect(await flagvane.waitUntilReady()).toBe(true);
    const [request] = service.received;
    expect(request?.method).toBe('GET');
    expect(request?.url).toBe('/v1/config');
    expect(request?.headers.authorization).toBe(`Bearer ${SDK_KEY}`);
    expect(request?.headers.accept).toBe('application/json');
    expect(request?.headers['user-agent']).toBe(`flagvane-typescript/${VERSION}`);
    expect(request?.headers['if-none-match']).toBeUndefined();
    expect(flagvane.configVersion).toBe(42);
  });

  it('evaluates every value type from the loaded snapshot', async () => {
    service.reply({ status: 200, body: SERVER_SNAPSHOT });
    const flagvane = client();
    await flagvane.waitUntilReady();
    expect(flagvane.stringValue('banner-text', 'none', { targetingKey: 'user-vip' })).toBe(
      'Welcome back, VIP',
    );
    expect(
      flagvane.numberValue('max-items', 0, {
        kind: 'multi',
        contexts: {
          user: { targetingKey: 'u' },
          org: { targetingKey: 'o', attributes: { seats: 250 } },
        },
      }),
    ).toBe(25.5);
    expect(flagvane.booleanValue('new-checkout', false, { targetingKey: 'user-in' })).toBe(true);
    expect(flagvane.jsonValue('checkout-layout', null, { targetingKey: 'user-in' })).toEqual({
      columns: 2,
      theme: 'dark',
    });
  });

  it('reports how a value was decided', async () => {
    service.reply({ status: 200, body: SERVER_SNAPSHOT });
    const flagvane = client();
    await flagvane.waitUntilReady();
    expect(
      flagvane.booleanDetails('internal-tools', false, {
        targetingKey: 'staff-1',
        attributes: { email: 'a@example.com' },
      }),
    ).toEqual({
      flagKey: 'internal-tools',
      value: true,
      variationIndex: 1,
      reason: 'TARGETING_MATCH',
      ruleId: 'staff',
      errorCode: null,
    });
    expect(flagvane.booleanDetails('maintenance-mode', true)).toEqual({
      flagKey: 'maintenance-mode',
      value: true,
      variationIndex: null,
      reason: 'DISABLED',
      ruleId: null,
      errorCode: null,
    });
  });

  it.each([
    ['a missing flag', 'no-such-flag', 'FLAG_NOT_FOUND'],
    ['an inherited object property', 'toString', 'FLAG_NOT_FOUND'],
    ['a value of another type', 'banner-text', 'TYPE_MISMATCH'],
  ])('returns the default for %s', async (_name, flagKey, errorCode) => {
    service.reply({ status: 200, body: SERVER_SNAPSHOT });
    const flagvane = client();
    await flagvane.waitUntilReady();
    expect(flagvane.booleanDetails(flagKey, true)).toEqual({
      flagKey,
      value: true,
      variationIndex: null,
      reason: 'ERROR',
      ruleId: null,
      errorCode,
    });
  });

  it('reports a refused pattern once and in the details', async () => {
    service.reply({ status: 200, body: refusing(SERVER_SNAPSHOT) });
    const flagvane = client();
    await flagvane.waitUntilReady();
    const context = { targetingKey: 'user-1', attributes: { email: 'aaa' } };
    expect(flagvane.stringValue('banner-text', 'none', context)).toBe('none');
    expect(flagvane.stringValue('banner-text', 'none', context)).toBe('none');
    expect(flagvane.stringDetails('banner-text', 'none', context)).toMatchObject({
      value: 'none',
      reason: 'ERROR',
      errorCode: 'MALFORMED_FLAG',
      errorMessage: REFUSAL,
    });
    expect(flagvane.stringDetails('no-such-flag', 'none').errorMessage).toBeUndefined();
    expect(logger.at('warn')).toEqual([
      `Flagvane served the default for flag "banner-text": ${REFUSAL}`,
    ]);
  });

  it('returns the engine error code for an invalid context', async () => {
    service.reply({ status: 200, body: SERVER_SNAPSHOT });
    const flagvane = client();
    await flagvane.waitUntilReady();
    expect(
      flagvane.booleanDetails('new-checkout', false, { kind: 'multi', contexts: {} }),
    ).toMatchObject({
      value: false,
      reason: 'ERROR',
      errorCode: 'INVALID_CONTEXT',
    });
  });

  it('returns defaults with PROVIDER_NOT_READY before the first snapshot loads', async () => {
    service.reply('hang');
    const flagvane = client();
    await until(() => service.received.length === 1);
    expect(flagvane.ready).toBe(false);
    expect(flagvane.configVersion).toBeNull();
    expect(flagvane.stringDetails('banner-text', 'fallback')).toEqual({
      flagKey: 'banner-text',
      value: 'fallback',
      variationIndex: null,
      reason: 'ERROR',
      ruleId: null,
      errorCode: 'PROVIDER_NOT_READY',
    });
  });

  it('stops waiting for readiness at the timeout', async () => {
    service.reply('hang');
    const flagvane = client();
    expect(await flagvane.waitUntilReady(20)).toBe(false);
  });

  it('sends If-None-Match and keeps the snapshot on 304', async () => {
    service.reply({ status: 200, body: SERVER_SNAPSHOT, etag: '"v42"' }, { status: 304 });
    const flagvane = client({ pollIntervalMs: 10 });
    await until(() => service.received.length >= 3);
    expect(service.received[1]?.headers['if-none-match']).toBe('"v42"');
    expect(service.received[2]?.headers['if-none-match']).toBe('"v42"');
    expect(flagvane.configVersion).toBe(42);
    expect(logger.messages).toEqual([]);
  });

  it('replaces the snapshot when a newer one is served', async () => {
    const newer = SERVER_SNAPSHOT.replace('"version": 42', '"version": 43');
    service.reply(
      { status: 200, body: SERVER_SNAPSHOT, etag: '"v42"' },
      { status: 200, body: newer, etag: '"v43"' },
    );
    const flagvane = client({ pollIntervalMs: 10 });
    await until(() => flagvane.configVersion === 43);
    await until(() => service.received.length >= 3);
    expect(service.received[2]?.headers['if-none-match']).toBe('"v43"');
  });

  it('notifies subscribers of each new snapshot, but not of 304s or failures', async () => {
    const newer = SERVER_SNAPSHOT.replace('"version": 42', '"version": 43');
    service.reply(
      { status: 200, body: SERVER_SNAPSHOT, etag: '"v42"' },
      { status: 304 },
      { status: 500 },
      { status: 200, body: newer, etag: '"v43"' },
      { status: 304 },
    );
    const seen: (number | null)[] = [];
    const flagvane = client({ pollIntervalMs: 10 });
    flagvane.subscribe(() => seen.push(flagvane.configVersion));
    await until(() => service.received.length >= 6);
    expect(seen).toEqual([42, 43]);
  });

  it('stops notifying after unsubscribe and isolates a throwing subscriber', async () => {
    const newer = SERVER_SNAPSHOT.replace('"version": 42', '"version": 43');
    service.reply(
      { status: 200, body: SERVER_SNAPSHOT, etag: '"v42"' },
      { status: 200, body: newer, etag: '"v43"' },
      { status: 304 },
    );
    const kept: number[] = [];
    const dropped: number[] = [];
    const flagvane = client({ pollIntervalMs: 10 });
    flagvane.subscribe(() => {
      throw new Error('listener broke');
    });
    flagvane.subscribe(() => kept.push(1));
    const unsubscribe = flagvane.subscribe(() => {
      dropped.push(1);
      unsubscribe();
      unsubscribe();
    });
    await until(() => flagvane.configVersion === 43);
    expect(kept).toEqual([1, 1]);
    expect(dropped).toEqual([1]);
    expect(logger.at('warn')).toEqual([
      'a Flagvane snapshot listener failed: listener broke',
      'a Flagvane snapshot listener failed: listener broke',
    ]);
  });

  it('accepts a gzip-encoded snapshot', async () => {
    service.reply({ status: 200, body: SERVER_SNAPSHOT, gzip: true });
    const flagvane = client();
    expect(await flagvane.waitUntilReady()).toBe(true);
  });

  it('warns once per outage, logs repeats at debug level and logs the recovery', async () => {
    service.reply(
      { status: 200, body: SERVER_SNAPSHOT, etag: '"v42"' },
      { status: 401 },
      { status: 503 },
      { status: 304 },
    );
    const flagvane = client({ pollIntervalMs: 10 });
    await until(() => logger.at('info').length === 1);
    expect(logger.at('warn')).toEqual([
      'Flagvane is offline because the SDK key was rejected (HTTP 401); serving config version 42 until it recovers',
    ]);
    expect(logger.at('debug')).toEqual([
      'Flagvane is still offline because the config service answered HTTP 503',
    ]);
    expect(logger.at('info')).toEqual(['Flagvane is back online']);
    expect(flagvane.booleanValue('new-checkout', false, { targetingKey: 'user-in' })).toBe(true);
  });

  it.each([
    ['a 403', { status: 403 }, 'the SDK key was rejected (HTTP 403)'],
    ['a server error', { status: 500 }, 'the config service answered HTTP 500'],
    [
      'an invalid snapshot',
      { status: 200, body: '{"schema_version": 1}' },
      'the config snapshot is invalid: version must be a non-negative integer',
    ],
    [
      'an unknown schema version',
      { status: 200, body: '{"schema_version": 3}' },
      'the config snapshot is invalid: unsupported schema_version 3; this SDK reads 1 to 2',
    ],
  ])('serves defaults after %s', async (_name, reply: Reply, cause) => {
    service.reply(reply);
    const flagvane = client();
    expect(await flagvane.waitUntilReady()).toBe(false);
    expect(flagvane.booleanValue('new-checkout', true)).toBe(true);
    expect(logger.at('warn')).toEqual([
      `Flagvane is offline because ${cause}; serving defaults until it recovers`,
    ]);
  });

  it('keeps the last good snapshot when a later one is invalid', async () => {
    service.reply(
      { status: 200, body: SERVER_SNAPSHOT, etag: '"v42"' },
      { status: 200, body: '{"schema_version": 3}', etag: '"v2"' },
    );
    const flagvane = client({ pollIntervalMs: 10 });
    await until(() => logger.at('warn').length === 1);
    expect(flagvane.configVersion).toBe(42);
    await until(() => service.received.length >= 3);
    expect(service.received[2]?.headers['if-none-match']).toBe('"v42"');
  });

  it('serves defaults when the service is unreachable', async () => {
    const stopped = new ConfigService();
    const stoppedUrl = await stopped.start();
    await stopped.stop();
    const flagvane = client({ baseUrl: stoppedUrl });
    expect(await flagvane.waitUntilReady()).toBe(false);
    expect(logger.at('warn')).toHaveLength(1);
    expect(logger.at('warn')[0]).toMatch(
      /^Flagvane is offline because the config service is unreachable: /,
    );
  });

  it('abandons a request that exceeds the request timeout', async () => {
    service.reply('hang');
    const flagvane = client({ requestTimeoutMs: 20 });
    expect(await flagvane.waitUntilReady()).toBe(false);
    expect(logger.at('warn')[0]).toMatch(
      /^Flagvane is offline because the config service is unreachable: /,
    );
  });

  it('aborts the in-flight poll on close, stops polling and keeps evaluating', async () => {
    service.reply({ status: 200, body: SERVER_SNAPSHOT }, 'hang');
    const flagvane = client({ pollIntervalMs: 10 });
    await until(() => service.received.length === 2);
    await flagvane.close();
    await flagvane.close();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(service.received).toHaveLength(2);
    expect(logger.messages).toEqual([]);
    expect(flagvane.booleanValue('new-checkout', false, { targetingKey: 'user-in' })).toBe(true);
  });

  it('follows the named CDN copy without the SDK key and revalidates on its own ETag', async () => {
    const cdnUrl = `${baseUrl}/cdn/token/latest.json`;
    service.reply(
      { status: 200, body: SERVER_SNAPSHOT, etag: '"v42"', snapshotUrl: cdnUrl },
      { status: 200, body: SERVER_SNAPSHOT, etag: '"cdn-1"' },
      { status: 304 },
    );
    const flagvane = client({ pollIntervalMs: 10 });
    await until(() => service.received.length >= 4);
    const [api, cdnFirst, cdnSecond] = service.received;
    expect(api?.url).toBe('/v1/config');
    expect(cdnFirst?.url).toBe('/cdn/token/latest.json');
    expect(cdnFirst?.headers.authorization).toBeUndefined();
    expect(cdnFirst?.headers['if-none-match']).toBeUndefined();
    expect(cdnSecond?.url).toBe('/cdn/token/latest.json');
    expect(cdnSecond?.headers['if-none-match']).toBe('"cdn-1"');
    expect(flagvane.configVersion).toBe(42);
    expect(logger.at('warn')).toEqual([]);
  });

  it('falls back to the config service in the same poll when the CDN refuses', async () => {
    const cdnUrl = `${baseUrl}/cdn/token/latest.json`;
    service.reply(
      { status: 200, body: SERVER_SNAPSHOT, etag: '"v42"', snapshotUrl: cdnUrl },
      { status: 403 },
      { status: 304 },
    );
    const flagvane = client({ pollIntervalMs: 10 });
    await until(() => service.received.length >= 4);
    const [, cdn, fallback, next] = service.received;
    expect(cdn?.url).toBe('/cdn/token/latest.json');
    expect(fallback?.url).toBe('/v1/config');
    expect(fallback?.headers.authorization).toBe(`Bearer ${SDK_KEY}`);
    expect(fallback?.headers['if-none-match']).toBe('"v42"');
    expect(next?.url).toBe('/v1/config');
    expect(flagvane.configVersion).toBe(42);
    expect(logger.at('warn')).toEqual([]);
    expect(logger.at('debug')[0]).toBe(
      'Flagvane is reading the config service because the snapshot CDN answered HTTP 403',
    );
  });

  it('falls back to the config service when the CDN is unreachable', async () => {
    const stopped = new ConfigService();
    const stoppedUrl = await stopped.start();
    await stopped.stop();
    service.reply(
      {
        status: 200,
        body: SERVER_SNAPSHOT,
        etag: '"v42"',
        snapshotUrl: `${stoppedUrl}/latest.json`,
      },
      { status: 304 },
    );
    const flagvane = client({ pollIntervalMs: 10 });
    await until(() => service.received.length >= 3);
    expect(service.received.every((request) => request.url === '/v1/config')).toBe(true);
    expect(flagvane.ready).toBe(true);
    expect(logger.at('warn')).toEqual([]);
  });

  it('ignores a snapshot URL that is not http or https', async () => {
    service.reply(
      { status: 200, body: SERVER_SNAPSHOT, etag: '"v42"', snapshotUrl: 'file:///etc/passwd' },
      { status: 304 },
    );
    client({ pollIntervalMs: 10 });
    await until(() => service.received.length >= 2);
    expect(service.received[1]?.url).toBe('/v1/config');
  });
});

describe('FlagvaneClient scheduling', () => {
  /**
   * A fetch that answers immediately and records when each call started.
   */
  class ScriptedFetch {
    readonly calls: number[] = [];
    failing = false;
    delayMs = 0;

    /**
     * The fetch function to inject.
     *
     * @returns A response or a rejection, per the current script.
     */
    readonly fetch: Fetch = async () => {
      this.calls.push(Date.now());
      if (this.delayMs > 0) {
        await new Promise((resolve) => setTimeout(resolve, this.delayMs));
      }
      if (this.failing) {
        throw new TypeError('fetch failed');
      }
      const response: FetchResponse = {
        status: 200,
        headers: { get: () => null },
        text: () => Promise.resolve(SERVER_SNAPSHOT),
      };
      return response;
    };
  }

  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('polls every 60 seconds by default', async () => {
    const scripted = new ScriptedFetch();
    const flagvane = new FlagvaneClient({
      sdkKey: SDK_KEY,
      baseUrl: 'https://config.test',
      fetch: scripted.fetch,
      logger: new RecordingLogger(),
    });
    await vi.advanceTimersByTimeAsync(59_999);
    expect(scripted.calls).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(scripted.calls).toHaveLength(2);
    await flagvane.close();
  });

  it('never polls faster than configured after a failure', async () => {
    const scripted = new ScriptedFetch();
    scripted.failing = true;
    const flagvane = new FlagvaneClient({
      sdkKey: SDK_KEY,
      baseUrl: 'https://config.test',
      pollIntervalMs: 5_000,
      fetch: scripted.fetch,
      logger: new RecordingLogger(),
    });
    await vi.advanceTimersByTimeAsync(4_999);
    expect(scripted.calls).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(scripted.calls).toHaveLength(2);
    await vi.advanceTimersByTimeAsync(4_999);
    expect(scripted.calls).toHaveLength(2);
    await flagvane.close();
  });

  it('measures the interval from the end of the previous poll', async () => {
    const scripted = new ScriptedFetch();
    scripted.delayMs = 3_000;
    const flagvane = new FlagvaneClient({
      sdkKey: SDK_KEY,
      baseUrl: 'https://config.test',
      pollIntervalMs: 5_000,
      fetch: scripted.fetch,
      logger: new RecordingLogger(),
    });
    await vi.advanceTimersByTimeAsync(20_000);
    const gaps = scripted.calls
      .slice(1)
      .map((start, index) => start - (scripted.calls[index] ?? 0));
    expect(gaps.length).toBeGreaterThan(0);
    expect(gaps.every((gap) => gap === 8_000)).toBe(true);
    await flagvane.close();
  });

  it('does not poll again after close', async () => {
    const scripted = new ScriptedFetch();
    const flagvane = new FlagvaneClient({
      sdkKey: SDK_KEY,
      baseUrl: 'https://config.test',
      fetch: scripted.fetch,
      logger: new RecordingLogger(),
    });
    await vi.advanceTimersByTimeAsync(0);
    await flagvane.close();
    await vi.advanceTimersByTimeAsync(600_000);
    expect(scripted.calls).toHaveLength(1);
  });
});

describe('FlagvaneClient settings', () => {
  const noFetch: Fetch = () => new Promise<FetchResponse>(() => undefined);

  it.each([
    ['an empty SDK key', { sdkKey: ' ' }, new TypeError('sdkKey must not be empty')],
    [
      'a base URL without a scheme',
      { baseUrl: 'config.test' },
      new TypeError('baseUrl must be an http:// or https:// URL'),
    ],
    [
      'a zero poll interval',
      { pollIntervalMs: 0 },
      new RangeError('pollIntervalMs must be a positive number of milliseconds'),
    ],
    [
      'an infinite request timeout',
      { requestTimeoutMs: Number.POSITIVE_INFINITY },
      new RangeError('requestTimeoutMs must be a positive number of milliseconds'),
    ],
  ])('rejects %s', (_name, overrides: Partial<FlagvaneClientOptions>, error) => {
    expect(
      () =>
        new FlagvaneClient({
          sdkKey: SDK_KEY,
          baseUrl: 'https://config.test',
          fetch: noFetch,
          ...overrides,
        }),
    ).toThrow(error);
  });
});

describe('FlagvaneClient base URL', () => {
  /**
   * Starts a client and returns the URL of its first config request.
   *
   * @param baseUrl - The base URL to configure.
   * @returns The URL the client fetched.
   */
  async function firstRequestUrl(baseUrl: string): Promise<string> {
    const urls: string[] = [];
    const fetch: Fetch = (url) => {
      urls.push(url);
      return Promise.reject(new TypeError('fetch failed'));
    };
    const flagvane = new FlagvaneClient({
      sdkKey: SDK_KEY,
      baseUrl,
      fetch,
      logger: new RecordingLogger(),
    });
    await flagvane.close();
    expect(urls).toHaveLength(1);
    return urls[0] ?? '';
  }

  it('trims trailing slashes from the base URL', async () => {
    expect(await firstRequestUrl('https://config.test///')).toBe('https://config.test/v1/config');
  });

  it('keeps a base URL that has no trailing slash', async () => {
    expect(await firstRequestUrl('https://config.test/flags')).toBe(
      'https://config.test/flags/v1/config',
    );
  });

  it('handles a very long run of slashes quickly', async () => {
    const slashes = '/'.repeat(100_000);
    const started = performance.now();
    const inner = await firstRequestUrl(`https://config.test${slashes}flags`);
    const trailing = await firstRequestUrl(`https://config.test${slashes}`);
    expect(performance.now() - started).toBeLessThan(1_000);
    expect(inner).toBe(`https://config.test${slashes}flags/v1/config`);
    expect(trailing).toBe('https://config.test/v1/config');
  });
});

/**
 * The client: polls an environment's config snapshot and evaluates flags locally.
 *
 * @packageDocumentation
 */

import type { EvaluationDetails } from './details.js';
import { evaluate, type EvaluationContext, type JSONValue } from './evaluation/index.js';
import { parseSnapshot, SnapshotError, type Snapshot } from './snapshot.js';
import { VERSION } from './version.js';

/**
 * The path polled under the base URL.
 */
export const CONFIG_PATH = '/v1/config';

const SLASH = '/'.charCodeAt(0);

/**
 * The default time between the end of one poll and the start of the next, in milliseconds.
 */
export const DEFAULT_POLL_INTERVAL_MS = 60_000;

/**
 * The default time to wait for each request, in milliseconds.
 */
export const DEFAULT_REQUEST_TIMEOUT_MS = 10_000;

const HTTP_OK = 200;
const HTTP_NOT_MODIFIED = 304;
const AUTH_FAILURES: ReadonlySet<number> = new Set([401, 403]);
const SNAPSHOT_URL_HEADER = 'flagvane-snapshot-url';

/**
 * The request options the client passes to `fetch`.
 */
export interface FetchInit {
  /** Always `GET`. */
  readonly method: 'GET';
  /** The request headers. */
  readonly headers: Record<string, string>;
  /** Aborts the request on timeout or when the client closes. */
  readonly signal: AbortSignal;
}

/**
 * The parts of a `fetch` response the client reads.
 */
export interface FetchResponse {
  /** The HTTP status code. */
  readonly status: number;
  /** The response headers. */
  readonly headers: { get(name: string): string | null };
  /**
   * Reads the decoded body.
   *
   * @returns The body as text.
   */
  text(): Promise<string>;
}

/**
 * A `fetch`-compatible function; the global `fetch` satisfies it.
 */
export type Fetch = (url: string, init: FetchInit) => Promise<FetchResponse>;

/**
 * Where the client reports connection problems; `console` satisfies it.
 */
export interface Logger {
  /**
   * Reports detail that is only useful when debugging.
   *
   * @param message - The message.
   */
  debug(message: string): void;
  /**
   * Reports a notable event, such as recovering from an outage.
   *
   * @param message - The message.
   */
  info(message: string): void;
  /**
   * Reports a problem, such as the start of an outage.
   *
   * @param message - The message.
   */
  warn(message: string): void;
}

/**
 * Settings for {@link FlagvaneClient}.
 */
export interface FlagvaneClientOptions {
  /** The environment's SDK key, sent as `Authorization: Bearer`. */
  readonly sdkKey: string;
  /** The config service's base URL; the client polls `{baseUrl}/v1/config`. */
  readonly baseUrl: string;
  /** Milliseconds between the end of one poll and the start of the next; defaults to 60 000. */
  readonly pollIntervalMs?: number;
  /** Milliseconds to wait for each request; defaults to 10 000. */
  readonly requestTimeoutMs?: number;
  /** How requests are sent; defaults to the global `fetch`. */
  readonly fetch?: Fetch;
  /** Where connection problems and refused patterns are reported; defaults to `console`. */
  readonly logger?: Logger;
}

/**
 * A timer that can stop holding a Node.js process open.
 */
interface Unrefable {
  unref(): unknown;
}

/**
 * Reports whether a timer handle has `unref`, as Node.js timers do and browser timers do not.
 *
 * @param timer - The handle `setTimeout` returned.
 * @returns Whether the handle can be unreferenced.
 */
function isUnrefable(timer: unknown): timer is Unrefable {
  return (
    typeof timer === 'object' &&
    timer !== null &&
    'unref' in timer &&
    typeof timer.unref === 'function'
  );
}

/**
 * Schedules a callback that never keeps a Node.js process alive on its own.
 *
 * @param callback - Called when the delay has passed.
 * @param delayMs - The delay in milliseconds.
 * @returns The timer handle, for `clearTimeout`.
 */
function backgroundTimer(callback: () => void, delayMs: number): ReturnType<typeof setTimeout> {
  const timer = setTimeout(callback, delayMs);
  if (isUnrefable(timer)) {
    timer.unref();
  }
  return timer;
}

/**
 * Rejects settings a client cannot work with.
 *
 * @param sdkKey - The environment's SDK key.
 * @param baseUrl - The config service's base URL.
 * @param pollIntervalMs - Milliseconds between polls.
 * @param requestTimeoutMs - Milliseconds to wait for each request.
 * @throws TypeError When the key is empty or the base URL is not an http(s) URL.
 * @throws RangeError When a duration is not a positive finite number.
 */
function validateOptions(
  sdkKey: string,
  baseUrl: string,
  pollIntervalMs: number,
  requestTimeoutMs: number,
): void {
  if (sdkKey.trim() === '') {
    throw new TypeError('sdkKey must not be empty');
  }
  if (!baseUrl.startsWith('https://') && !baseUrl.startsWith('http://')) {
    throw new TypeError('baseUrl must be an http:// or https:// URL');
  }
  const durations: ReadonlyArray<readonly [string, number]> = [
    ['pollIntervalMs', pollIntervalMs],
    ['requestTimeoutMs', requestTimeoutMs],
  ];
  for (const [name, value] of durations) {
    if (!Number.isFinite(value) || value <= 0) {
      throw new RangeError(`${name} must be a positive number of milliseconds`);
    }
  }
}

/**
 * Removes every trailing slash from a URL in linear time.
 *
 * @param url - The URL to trim.
 * @returns The URL without trailing slashes.
 */
function trimTrailingSlashes(url: string): string {
  let end = url.length;
  while (end > 0 && url.charCodeAt(end - 1) === SLASH) {
    end -= 1;
  }
  return url.slice(0, end);
}

/**
 * Describes a thrown value for a log message.
 *
 * @param error - The thrown value.
 * @returns Its message, or its string form.
 */
function describe(error: unknown): string {
  if (error instanceof Error) {
    return error.message === '' ? error.name : error.message;
  }
  return String(error);
}

/**
 * Accepts a boolean.
 *
 * @param value - The served value.
 * @returns Whether it is a boolean.
 */
function isBoolean(value: JSONValue): value is boolean {
  return typeof value === 'boolean';
}

/**
 * Accepts a string.
 *
 * @param value - The served value.
 * @returns Whether it is a string.
 */
function isString(value: JSONValue): value is string {
  return typeof value === 'string';
}

/**
 * Accepts a number.
 *
 * @param value - The served value.
 * @returns Whether it is a number.
 */
function isNumber(value: JSONValue): value is number {
  return typeof value === 'number';
}

/**
 * Accepts any JSON value.
 *
 * @param value - The served value.
 * @returns Whether a value was served, which is always the case for a decoded snapshot.
 */
function isJson(value: JSONValue): value is JSONValue {
  return value !== undefined;
}

/**
 * Polls one environment's config snapshot and evaluates flags locally.
 *
 * The first poll starts as soon as the client is created. Each later poll starts
 * `pollIntervalMs` after the previous one finished, whether it succeeded or failed, so the client
 * never polls faster than configured. Polls are conditional on the held snapshot's ETag, so an
 * unchanged config costs a `304` with no body.
 *
 * Until a snapshot loads, and whenever a flag cannot be evaluated, the evaluation methods return
 * the caller's default. When the service is unreachable the client keeps serving the last
 * snapshot it loaded and logs one warning per outage. Evaluation never throws and never waits on
 * the network. The polling timer does not keep a Node.js process alive.
 */
export class FlagvaneClient {
  private readonly url: string;
  private readonly sdkKey: string;
  private readonly pollIntervalMs: number;
  private readonly requestTimeoutMs: number;
  private readonly fetch: Fetch;
  private readonly logger: Logger;
  private readonly firstPoll: Promise<void>;
  private snapshot: Snapshot | null = null;
  private etag: string | null = null;
  private snapshotUrl: string | null = null;
  private cdnEtag: string | null = null;
  private offlineReported = false;
  private closed = false;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private inFlight: AbortController | null = null;
  private running: Promise<void>;
  private readonly listeners = new Set<() => void>();
  private readonly refusals = new Set<string>();

  /**
   * Creates the client and starts polling.
   *
   * @param options - The client's settings.
   * @throws TypeError When the key is empty or the base URL is not an http(s) URL.
   * @throws RangeError When a duration is not a positive finite number.
   */
  constructor(options: FlagvaneClientOptions) {
    const pollIntervalMs = options.pollIntervalMs ?? DEFAULT_POLL_INTERVAL_MS;
    const requestTimeoutMs = options.requestTimeoutMs ?? DEFAULT_REQUEST_TIMEOUT_MS;
    validateOptions(options.sdkKey, options.baseUrl, pollIntervalMs, requestTimeoutMs);
    this.url = trimTrailingSlashes(options.baseUrl) + CONFIG_PATH;
    this.sdkKey = options.sdkKey;
    this.pollIntervalMs = pollIntervalMs;
    this.requestTimeoutMs = requestTimeoutMs;
    this.fetch = options.fetch ?? ((url, init) => fetch(url, init));
    this.logger = options.logger ?? console;
    this.running = this.poll();
    this.firstPoll = this.running;
  }

  /**
   * Whether a snapshot has loaded, so evaluations use real config rather than defaults.
   *
   * @returns `true` once a snapshot has loaded.
   */
  get ready(): boolean {
    return this.snapshot !== null;
  }

  /**
   * The loaded snapshot's version, or `null` until one has loaded.
   *
   * @returns The snapshot version, or `null` before the first load.
   */
  get configVersion(): number | null {
    return this.snapshot === null ? null : this.snapshot.version;
  }

  /**
   * Waits until the first poll has finished, successfully or not.
   *
   * @param timeoutMs - The most milliseconds to wait; omit to wait however long the first poll
   *   takes.
   * @returns Whether a snapshot has loaded.
   */
  async waitUntilReady(timeoutMs?: number): Promise<boolean> {
    if (timeoutMs === undefined) {
      await this.firstPoll;
      return this.ready;
    }
    let timer: ReturnType<typeof setTimeout> | undefined;
    const deadline = new Promise<void>((resolve) => {
      timer = backgroundTimer(resolve, timeoutMs);
    });
    try {
      await Promise.race([this.firstPoll, deadline]);
    } finally {
      clearTimeout(timer);
    }
    return this.ready;
  }

  /**
   * Stops polling, aborts any in-flight request and waits for it to settle. Calling it again does
   * nothing.
   *
   * Evaluation keeps working after close, against the last snapshot loaded.
   *
   * @returns Resolves once no poll is running.
   */
  async close(): Promise<void> {
    this.closed = true;
    if (this.timer !== null) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    this.inFlight?.abort();
    await this.running;
  }

  /**
   * Registers a callback for each newly loaded snapshot.
   *
   * The callback runs after the client has started serving the new snapshot, so evaluations made
   * inside it already see the new config. It does not run for unchanged (`304`) or failed polls.
   * A callback that throws is reported to the logger and does not affect polling or other
   * callbacks. Registering the same function twice registers it twice.
   *
   * @param listener - Called with no arguments whenever a new snapshot loads.
   * @returns A function that removes this registration; calling it again does nothing.
   */
  subscribe(listener: () => void): () => void {
    const registration = (): void => listener();
    this.listeners.add(registration);
    return () => {
      this.listeners.delete(registration);
    };
  }

  /**
   * Evaluates a boolean flag.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or does not serve a boolean.
   * @param context - The evaluation context; defaults to an anonymous user.
   * @returns The served value or the default.
   */
  booleanValue(flagKey: string, defaultValue: boolean, context?: EvaluationContext): boolean {
    return this.booleanDetails(flagKey, defaultValue, context).value;
  }

  /**
   * Evaluates a boolean flag, with how the value was decided.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or does not serve a boolean.
   * @param context - The evaluation context; defaults to an anonymous user.
   * @returns The value with its variation index, reason, rule id and error code.
   */
  booleanDetails(
    flagKey: string,
    defaultValue: boolean,
    context?: EvaluationContext,
  ): EvaluationDetails<boolean> {
    return this.details(flagKey, defaultValue, context, isBoolean);
  }

  /**
   * Evaluates a string flag.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or does not serve a string.
   * @param context - The evaluation context; defaults to an anonymous user.
   * @returns The served value or the default.
   */
  stringValue(flagKey: string, defaultValue: string, context?: EvaluationContext): string {
    return this.stringDetails(flagKey, defaultValue, context).value;
  }

  /**
   * Evaluates a string flag, with how the value was decided.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or does not serve a string.
   * @param context - The evaluation context; defaults to an anonymous user.
   * @returns The value with its variation index, reason, rule id and error code.
   */
  stringDetails(
    flagKey: string,
    defaultValue: string,
    context?: EvaluationContext,
  ): EvaluationDetails<string> {
    return this.details(flagKey, defaultValue, context, isString);
  }

  /**
   * Evaluates a number flag.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or does not serve a number.
   * @param context - The evaluation context; defaults to an anonymous user.
   * @returns The served value or the default.
   */
  numberValue(flagKey: string, defaultValue: number, context?: EvaluationContext): number {
    return this.numberDetails(flagKey, defaultValue, context).value;
  }

  /**
   * Evaluates a number flag, with how the value was decided.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or does not serve a number.
   * @param context - The evaluation context; defaults to an anonymous user.
   * @returns The value with its variation index, reason, rule id and error code.
   */
  numberDetails(
    flagKey: string,
    defaultValue: number,
    context?: EvaluationContext,
  ): EvaluationDetails<number> {
    return this.details(flagKey, defaultValue, context, isNumber);
  }

  /**
   * Evaluates a JSON flag.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated.
   * @param context - The evaluation context; defaults to an anonymous user.
   * @returns The served value or the default.
   */
  jsonValue(flagKey: string, defaultValue: JSONValue, context?: EvaluationContext): JSONValue {
    return this.jsonDetails(flagKey, defaultValue, context).value;
  }

  /**
   * Evaluates a JSON flag, with how the value was decided.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated.
   * @param context - The evaluation context; defaults to an anonymous user.
   * @returns The value with its variation index, reason, rule id and error code.
   */
  jsonDetails(
    flagKey: string,
    defaultValue: JSONValue,
    context?: EvaluationContext,
  ): EvaluationDetails<JSONValue> {
    return this.details(flagKey, defaultValue, context, isJson);
  }

  /**
   * Evaluates a flag and keeps its value only if it has the requested type.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or serves no value of the type.
   * @param context - The evaluation context; defaults to an anonymous user.
   * @param accept - Whether a served value has the requested type.
   * @returns The value with its variation index, reason, rule id and error code.
   */
  private details<T>(
    flagKey: string,
    defaultValue: T,
    context: EvaluationContext | undefined,
    accept: (value: JSONValue) => value is JSONValue & T,
  ): EvaluationDetails<T> {
    const fallback = (
      reason: EvaluationDetails<T>['reason'],
      errorCode: EvaluationDetails<T>['errorCode'],
      ruleId: string | null = null,
    ): EvaluationDetails<T> => ({
      flagKey,
      value: defaultValue,
      variationIndex: null,
      reason,
      ruleId,
      errorCode,
    });
    const snapshot = this.snapshot;
    if (snapshot === null) {
      return fallback('ERROR', 'PROVIDER_NOT_READY');
    }
    if (!Object.hasOwn(snapshot.flags, flagKey)) {
      return fallback('ERROR', 'FLAG_NOT_FOUND');
    }
    const result = evaluate(
      snapshot.flags[flagKey],
      context ?? {},
      snapshot.segments,
      snapshot.flags,
      snapshot.hashSalt,
    );
    if (result.reason === 'ERROR') {
      const failed = fallback('ERROR', result.error_code);
      const message = result.error_message;
      if (message === undefined) {
        return failed;
      }
      this.reportRefusal(flagKey, message);
      return { ...failed, errorMessage: message };
    }
    if (result.variation_index === null) {
      return fallback(result.reason, null, result.rule_id);
    }
    const value = result.value;
    if (!accept(value)) {
      return fallback('ERROR', 'TYPE_MISMATCH');
    }
    return {
      flagKey,
      value,
      variationIndex: result.variation_index,
      reason: result.reason,
      ruleId: result.rule_id,
      errorCode: null,
    };
  }

  /**
   * Builds the headers of the next poll, conditional on the held snapshot's ETag. A CDN read
   * carries no SDK key: the unguessable URL is its authorization.
   *
   * @param cdnUrl - The CDN URL being read, or `null` for the config service.
   * @returns The request headers.
   */
  private headers(cdnUrl: string | null): Record<string, string> {
    const headers: Record<string, string> = { Accept: 'application/json' };
    if (cdnUrl === null) {
      headers['Authorization'] = `Bearer ${this.sdkKey}`;
    }
    if (!('document' in globalThis)) {
      headers['User-Agent'] = `flagvane-typescript/${VERSION}`;
    }
    const etag = cdnUrl === null ? this.etag : this.cdnEtag;
    if (etag !== null) {
      headers['If-None-Match'] = etag;
    }
    return headers;
  }

  /**
   * Fetches the snapshot once, falling back from the CDN to the config service, records the
   * outcome and schedules the next poll; never rejects.
   *
   * @returns Resolves when the poll has finished.
   */
  private async poll(): Promise<void> {
    let retry = true;
    while (retry && !this.closed) {
      retry = await this.fetchOnce();
    }
    if (!this.closed) {
      this.timer = backgroundTimer(() => {
        this.timer = null;
        this.running = this.poll();
      }, this.pollIntervalMs);
    }
  }

  /**
   * Makes one request, to the CDN copy when one is known and otherwise to the config service.
   *
   * @returns Whether the poll should be repeated at once against the config service, because a
   *   CDN read failed.
   */
  private async fetchOnce(): Promise<boolean> {
    const cdnUrl = this.snapshotUrl;
    const controller = new AbortController();
    this.inFlight = controller;
    const timeout = backgroundTimer(() => controller.abort(), this.requestTimeoutMs);
    try {
      const response = await this.fetch(cdnUrl ?? this.url, {
        method: 'GET',
        headers: this.headers(cdnUrl),
        signal: controller.signal,
      });
      const body = await response.text();
      const etag = response.headers.get('etag');
      if (cdnUrl !== null) {
        return this.recordCdnResponse(response.status, etag, body);
      }
      this.recordResponse(response.status, etag, body, response.headers.get(SNAPSHOT_URL_HEADER));
      return false;
    } catch (error) {
      if (this.closed) {
        return false;
      }
      if (cdnUrl !== null) {
        this.leaveCdn(`the snapshot CDN is unreachable: ${describe(error)}`);
        return true;
      }
      this.offline(`the config service is unreachable: ${describe(error)}`);
      return false;
    } finally {
      clearTimeout(timeout);
      this.inFlight = null;
    }
  }

  /**
   * Applies a CDN response, dropping the CDN on anything but a usable snapshot or 304.
   *
   * @param status - The HTTP status code.
   * @param etag - The response's ETag, if any.
   * @param body - The response body.
   * @returns Whether the poll should be repeated against the config service.
   * @throws {Error} Whatever parsing the body throws other than a {@link SnapshotError}.
   */
  private recordCdnResponse(status: number, etag: string | null, body: string): boolean {
    if (status === HTTP_NOT_MODIFIED) {
      this.recovered();
      return false;
    }
    if (status !== HTTP_OK) {
      this.leaveCdn(`the snapshot CDN answered HTTP ${status}`);
      return true;
    }
    let snapshot: Snapshot;
    try {
      snapshot = parseSnapshot(body);
    } catch (error) {
      if (!(error instanceof SnapshotError)) {
        throw error;
      }
      this.leaveCdn(`the CDN snapshot is invalid: ${error.message}`);
      return true;
    }
    this.snapshot = snapshot;
    this.cdnEtag = etag;
    this.recovered();
    this.notify();
    return false;
  }

  /**
   * Adopts the CDN URL the config service named, or stops using one it no longer names.
   *
   * @param snapshotUrl - The `Flagvane-Snapshot-URL` header, if present.
   */
  private follow(snapshotUrl: string | null): void {
    const usable = snapshotUrl !== null && /^https?:\/\//.test(snapshotUrl) ? snapshotUrl : null;
    if (usable !== this.snapshotUrl) {
      this.snapshotUrl = usable;
      this.cdnEtag = null;
    }
  }

  /**
   * Stops reading the CDN until the config service names it again.
   *
   * @param cause - What went wrong.
   */
  private leaveCdn(cause: string): void {
    this.snapshotUrl = null;
    this.cdnEtag = null;
    this.logger.debug(`Flagvane is reading the config service because ${cause}`);
  }

  /**
   * Applies a config service response: stores a new snapshot, keeps the current one on 304, or
   * notes the failure.
   *
   * @param status - The HTTP status code.
   * @param etag - The response's ETag, if any.
   * @param body - The response body.
   * @param snapshotUrl - The CDN URL the response names, if any.
   * @throws {Error} Whatever parsing the body throws other than a {@link SnapshotError}.
   */
  private recordResponse(
    status: number,
    etag: string | null,
    body: string,
    snapshotUrl: string | null,
  ): void {
    if (status === HTTP_OK || status === HTTP_NOT_MODIFIED) {
      this.follow(snapshotUrl);
    }
    if (status === HTTP_NOT_MODIFIED) {
      this.recovered();
      return;
    }
    if (AUTH_FAILURES.has(status)) {
      this.offline(`the SDK key was rejected (HTTP ${status})`);
      return;
    }
    if (status !== HTTP_OK) {
      this.offline(`the config service answered HTTP ${status}`);
      return;
    }
    let snapshot: Snapshot;
    try {
      snapshot = parseSnapshot(body);
    } catch (error) {
      if (!(error instanceof SnapshotError)) {
        throw error;
      }
      this.offline(`the config snapshot is invalid: ${error.message}`);
      return;
    }
    this.snapshot = snapshot;
    this.etag = etag;
    this.recovered();
    this.notify();
  }

  /**
   * Runs every registered listener, reporting any that throws.
   */
  private notify(): void {
    for (const listener of [...this.listeners]) {
      try {
        listener();
      } catch (error) {
        this.logger.warn(`a Flagvane snapshot listener failed: ${describe(error)}`);
      }
    }
  }

  /**
   * Warns that a flag served the caller's default because its config is refused, once for each cause.
   *
   * @param flagKey - The flag key.
   * @param message - Why the config is refused.
   */
  private reportRefusal(flagKey: string, message: string): void {
    const refusal = `Flagvane served the default for flag "${flagKey}": ${message}`;
    if (!this.refusals.has(refusal)) {
      this.refusals.add(refusal);
      this.logger.warn(refusal);
    }
  }

  /**
   * Logs the first failure of an outage as a warning and later ones at debug level.
   *
   * @param cause - What went wrong.
   */
  private offline(cause: string): void {
    if (this.offlineReported) {
      this.logger.debug(`Flagvane is still offline because ${cause}`);
      return;
    }
    this.offlineReported = true;
    const serving = this.snapshot === null ? 'defaults' : `config version ${this.snapshot.version}`;
    this.logger.warn(`Flagvane is offline because ${cause}; serving ${serving} until it recovers`);
  }

  /**
   * Logs the end of an outage, once.
   */
  private recovered(): void {
    if (this.offlineReported) {
      this.offlineReported = false;
      this.logger.info('Flagvane is back online');
    }
  }
}

/**
 * TypeScript SDK for Flagvane feature flags and experiments.
 *
 * `FlagvaneClient` polls an environment's config snapshot with the global `fetch` and evaluates
 * flags locally, with no runtime dependencies. The OpenFeature providers live in the separate
 * `flagvane/openfeature` entry point and are never imported here.
 *
 * @packageDocumentation
 */

export {
  CONFIG_PATH,
  DEFAULT_POLL_INTERVAL_MS,
  DEFAULT_REQUEST_TIMEOUT_MS,
  FlagvaneClient,
} from './client.js';
export type { Fetch, FetchInit, FetchResponse, FlagvaneClientOptions, Logger } from './client.js';
export type { ClientErrorCode, EvaluationDetails, FlagErrorCode } from './details.js';
export { parseSnapshot, SCHEMA_VERSION, SnapshotError } from './snapshot.js';
export type { ConfigObject, Snapshot } from './snapshot.js';
export { VERSION } from './version.js';

export * from './evaluation/index.js';

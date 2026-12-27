/**
 * The result of a typed flag evaluation and the SDK's error codes.
 *
 * @packageDocumentation
 */

import type { ErrorCode, Reason } from './evaluation/index.js';

/**
 * Why the client returned the caller's default without consulting the engine's result.
 */
export type ClientErrorCode = 'PROVIDER_NOT_READY' | 'FLAG_NOT_FOUND' | 'TYPE_MISMATCH';

/**
 * Every error code a typed evaluation can report: the engine's and the client's.
 */
export type FlagErrorCode = ErrorCode | ClientErrorCode;

/**
 * A typed flag value with how it was decided.
 */
export interface EvaluationDetails<T> {
  /** The evaluated flag's key. */
  readonly flagKey: string;
  /** The served value, or the caller's default when nothing usable was served. */
  readonly value: T;
  /** The served variation's index, or `null` when the default was returned. */
  readonly variationIndex: number | null;
  /** The OpenFeature resolution reason. */
  readonly reason: Reason;
  /** The id of the matching rule, when a rule decided the result. */
  readonly ruleId: string | null;
  /** Why the default was returned, set only when `reason` is `ERROR`. */
  readonly errorCode: FlagErrorCode | null;
  /** What to fix, set only when `errorCode` alone does not say, as for a refused `matches` pattern. */
  readonly errorMessage?: string;
}

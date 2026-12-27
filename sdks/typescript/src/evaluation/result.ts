/**
 * The evaluation result, its OpenFeature reasons and the engine's error codes.
 *
 * @packageDocumentation
 */

import type { JSONValue } from './types.js';

/**
 * The OpenFeature resolution reason reported with a result.
 */
export type Reason = 'STATIC' | 'TARGETING_MATCH' | 'SPLIT' | 'DISABLED' | 'DEFAULT' | 'ERROR';

/**
 * Why an evaluation failed; set only when the reason is `ERROR`.
 */
export type ErrorCode =
  | 'MALFORMED_FLAG'
  | 'MALFORMED_SEGMENT'
  | 'INVALID_CONTEXT'
  | 'BUCKET_BY_MISSING'
  | 'PREREQUISITE_CYCLE'
  | 'SEGMENT_CYCLE'
  | 'GENERAL';

/**
 * The outcome of evaluating one flag for one context, in the conformance fixtures' wire shape.
 */
export interface EvaluationResult {
  /** The served variation's value, or `null` when no variation is served. */
  readonly value: JSONValue;
  /** The served variation's index, or `null` when no variation is served. */
  readonly variation_index: number | null;
  /** The OpenFeature resolution reason. */
  readonly reason: Reason;
  /** The id of the matching rule, when a rule decided the result. */
  readonly rule_id: string | null;
  /** Why evaluation failed, set only when `reason` is `ERROR`. */
  readonly error_code: ErrorCode | null;
  /** The first prerequisite that was not met, when one turned the flag off. */
  readonly prerequisite_key: string | null;
  /** What to fix, set only when `error_code` alone does not say, as for a refused `matches` pattern. */
  readonly error_message?: string;
}

/**
 * Thrown inside the engine to abandon an evaluation; `evaluate` turns it into an `ERROR` result.
 */
export class EvaluationError extends Error {
  /** The error code reported on the result. */
  readonly code: ErrorCode;
  /** The error message reported on the result, if any. */
  readonly detail: string | undefined;

  /**
   * Creates the error.
   *
   * @param code - The error code reported on the result.
   * @param detail - The error message reported on the result, if any.
   */
  constructor(code: ErrorCode, detail?: string) {
    super(code);
    this.detail = detail;
    this.name = 'EvaluationError';
    this.code = code;
  }
}

/**
 * Abandons the evaluation.
 *
 * @param code - The error code reported on the result.
 * @throws {@link EvaluationError} Always.
 */
export function fail(code: ErrorCode): never {
  throw new EvaluationError(code);
}

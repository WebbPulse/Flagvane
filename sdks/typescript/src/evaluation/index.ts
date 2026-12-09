/**
 * Pure, dependency-free flag evaluation, byte-compatible with the Python engine.
 *
 * @packageDocumentation
 */

export { BUCKET_COUNT, bucket } from './bucketing.js';
export { evaluate } from './engine.js';
export type { ErrorCode, EvaluationResult, Reason } from './result.js';
export type {
  ClauseConfig,
  ContextPartConfig,
  EvaluationContext,
  FlagConfig,
  JSONValue,
  MultiContextConfig,
  Operator,
  PrerequisiteConfig,
  RolloutConfig,
  RuleConfig,
  SegmentConfig,
  SegmentRuleConfig,
  ServeConfig,
  SingleContextConfig,
  TargetConfig,
  WeightedVariation,
} from './types.js';

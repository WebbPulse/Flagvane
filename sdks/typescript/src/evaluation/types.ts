/**
 * Typed shapes of the engine's inputs: flag configs, segments and evaluation contexts.
 *
 * These mirror the JSON wire format of the conformance fixtures under `spec/conformance`. The
 * engine accepts any value and validates it, so these types document callers' inputs without
 * being required at runtime.
 *
 * @packageDocumentation
 */

/**
 * Any value representable as JSON.
 */
export type JSONValue =
  boolean | number | string | null | JSONValue[] | { [key: string]: JSONValue };

/**
 * A clause operator.
 */
export type Operator =
  | 'eq'
  | 'in'
  | 'contains'
  | 'starts_with'
  | 'ends_with'
  | 'matches'
  | 'lt'
  | 'lte'
  | 'gt'
  | 'gte'
  | 'semver_eq'
  | 'semver_lt'
  | 'semver_lte'
  | 'semver_gt'
  | 'semver_gte'
  | 'before'
  | 'after'
  | 'segment_match';

/**
 * One attribute test; a rule matches when all of its clauses match.
 */
export interface ClauseConfig {
  /** The operator. */
  op: Operator;
  /** The operands. */
  values: JSONValue[];
  /** The attribute tested; `key` reads the targeting key. Omitted for `segment_match`. */
  attribute?: string;
  /** The context kind whose attribute is tested; defaults to `user`. */
  context_kind?: string;
  /** Whether a match is inverted. */
  negate?: boolean;
  /** Whether `values` are digests under the client snapshot's `hash_salt`; `eq` and `in` only. */
  hashed?: boolean;
}

/**
 * A variation index and its weight in thousandths of a percent.
 */
export interface WeightedVariation {
  /** The variation index. */
  variation: number;
  /** The weight; a rollout's weights sum to 100000. */
  weight: number;
}

/**
 * A percentage split whose weights sum to 100000.
 */
export interface RolloutConfig {
  /** The weighted variations in bucket order. */
  variations: WeightedVariation[];
  /** The attribute bucketed; defaults to `key`, the targeting key. */
  bucket_by?: string;
  /** The context kind whose attribute is bucketed; defaults to `user`. */
  context_kind?: string;
}

/**
 * What to serve: exactly one of a fixed variation index or a rollout.
 */
export interface ServeConfig {
  /** A fixed variation index. */
  variation?: number;
  /** A percentage rollout. */
  rollout?: RolloutConfig;
}

/**
 * Serves a variation to listed targeting keys of one context kind.
 */
export interface TargetConfig {
  /** The targeting keys. */
  values: string[];
  /** The variation index served. */
  variation: number;
  /** The context kind whose targeting key is checked; defaults to `user`. */
  context_kind?: string;
  /** Whether `values` are digests under the client snapshot's `hash_salt`. */
  hashed?: boolean;
}

/**
 * A targeting rule: clauses plus exactly one of a variation or a rollout.
 */
export interface RuleConfig extends ServeConfig {
  /** The rule's stable id, unique within the flag. */
  id: string;
  /** The clauses, all of which must match. */
  clauses: ClauseConfig[];
}

/**
 * Another flag that must be on and serving the given variation index.
 */
export interface PrerequisiteConfig {
  /** The prerequisite flag's key. */
  key: string;
  /** The variation index it must serve. */
  variation: number;
}

/**
 * A flag's configuration in one environment.
 */
export interface FlagConfig {
  /** The flag key. */
  key: string;
  /** Whether targeting is on. */
  on: boolean;
  /** The bucketing salt. */
  salt: string;
  /** The variation values. */
  variations: JSONValue[];
  /** What is served when no target or rule matches. */
  fallthrough: ServeConfig;
  /** The index served when off, or `null` to serve nothing. */
  off_variation?: number | null;
  /** The individual target lists. */
  targets?: TargetConfig[];
  /** The targeting rules, in order. */
  rules?: RuleConfig[];
  /** The prerequisite flags, in order. */
  prerequisites?: PrerequisiteConfig[];
  /** The config version; ignored by evaluation. */
  version?: number;
}

/**
 * A segment rule; the context is in the segment when all clauses match.
 */
export interface SegmentRuleConfig {
  /** The rule's id, unique within the segment. */
  id: string;
  /** The clauses, all of which must match. */
  clauses: ClauseConfig[];
}

/**
 * A reusable audience of included keys, excluded keys and rules.
 */
export interface SegmentConfig {
  /** The segment key. */
  key?: string;
  /** The context kind whose targeting key is listed; defaults to `user`. */
  context_kind?: string;
  /** Targeting keys always in the segment. */
  included?: string[];
  /** Targeting keys never in the segment unless included. */
  excluded?: string[];
  /** Rules that put a context in the segment. */
  rules?: SegmentRuleConfig[];
}

/**
 * One kind's part of a multi-kind context.
 */
export interface ContextPartConfig {
  /** The targeting key. */
  targetingKey?: string;
  /** The custom attributes. */
  attributes?: { [name: string]: JSONValue };
}

/**
 * A context of a single kind; `kind` defaults to `user`.
 */
export interface SingleContextConfig extends ContextPartConfig {
  /** The context kind. */
  kind?: string;
}

/**
 * A context carrying several kinds, such as a user and their org.
 */
export interface MultiContextConfig {
  /** Marks the context as multi-kind. */
  kind: 'multi';
  /** The parts keyed by kind. */
  contexts: { [kind: string]: ContextPartConfig };
}

/**
 * An evaluation context of one kind or several.
 */
export type EvaluationContext = SingleContextConfig | MultiContextConfig;

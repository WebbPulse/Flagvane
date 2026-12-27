/**
 * The evaluation algorithm: off, prerequisites, targets, rules, then fallthrough.
 *
 * @packageDocumentation
 */

import { bucket } from './bucketing.js';
import { valueDigest } from './hashing.js';
import {
  field,
  isList,
  isMapping,
  parseContext,
  parseFlag,
  parseSegment,
  type Clause,
  type ContextPart,
  type Flag,
  type Mapping,
  type Prerequisite,
  type Rollout,
  type Segment,
  type Serve,
  type Target,
} from './model.js';
import { isNumber } from './operators.js';
import { EvaluationError, fail, type EvaluationResult, type Reason } from './result.js';

/**
 * Evaluates a flag for a context.
 *
 * The flag and context are validated in full before evaluation. Segments and prerequisite flags
 * are validated when evaluation first reaches them. This never throws: malformed input, cycles
 * and any unexpected failure yield an `ERROR` result carrying an error code, with a message naming
 * any refused `matches` pattern.
 *
 * @param flag - The flag config, shaped like `FlagConfig`.
 * @param context - The evaluation context, shaped like `EvaluationContext`.
 * @param segments - Segment configs keyed by segment key, each shaped like `SegmentConfig`.
 * @param flagsByKey - Flag configs keyed by flag key, used to resolve prerequisites.
 * @param hashSalt - The client snapshot's `hash_salt`, which hashed targets and clauses need.
 * @returns The served value with its variation index, reason and, where applicable, rule id.
 */
export function evaluate(
  flag: unknown,
  context: unknown,
  segments: unknown,
  flagsByKey: unknown,
  hashSalt: string | null = null,
): EvaluationResult {
  try {
    const parsedFlag = parseFlag(flag, hashSalt);
    const parsedContext = parseContext(context);
    if (!isMapping(segments)) {
      return fail('MALFORMED_SEGMENT');
    }
    if (!isMapping(flagsByKey)) {
      return fail('MALFORMED_FLAG');
    }
    return new Evaluation(parsedContext, segments, flagsByKey, hashSalt).flag(parsedFlag, [
      parsedFlag.key,
    ]);
  } catch (error) {
    const known = error instanceof EvaluationError ? error : null;
    return {
      value: null,
      variation_index: null,
      reason: 'ERROR',
      rule_id: null,
      error_code: known?.code ?? 'GENERAL',
      prerequisite_key: null,
      ...(known?.detail !== undefined && { error_message: known.detail }),
    };
  }
}

/**
 * State for one top-level evaluation: the context and the lookup tables.
 */
class Evaluation {
  private readonly context: ReadonlyMap<string, ContextPart>;
  private readonly segments: Mapping;
  private readonly flagsByKey: Mapping;
  private readonly hashSalt: string | null;
  private readonly parsedSegments = new Map<string, Segment>();

  /**
   * Creates the evaluation.
   *
   * @param context - The parsed context.
   * @param segments - Raw segments keyed by segment key.
   * @param flagsByKey - Raw flags keyed by flag key.
   * @param hashSalt - The client snapshot's `hash_salt`, if it has one.
   */
  constructor(
    context: ReadonlyMap<string, ContextPart>,
    segments: Mapping,
    flagsByKey: Mapping,
    hashSalt: string | null,
  ) {
    this.context = context;
    this.segments = segments;
    this.flagsByKey = flagsByKey;
    this.hashSalt = hashSalt;
  }

  /**
   * Reports whether a context's targeting key is in a target list.
   *
   * @param target - The target.
   * @returns Whether the target's kind has a key listed, by digest when the list is hashed.
   */
  private targeted(target: Target): boolean {
    const key = this.context.get(target.contextKind)?.targetingKey;
    if (key === undefined || key === null) {
      return false;
    }
    if (!target.hashed) {
      return target.values.has(key);
    }
    const digest = valueDigest(this.hashSalt ?? '', key);
    return digest !== null && target.values.has(digest);
  }

  /**
   * Evaluates one flag.
   *
   * @param flag - The flag.
   * @param path - The keys of the flags whose prerequisites led here, this flag last.
   * @returns The result; never an `ERROR` result, since errors throw.
   * @throws {@link EvaluationError} Evaluation failed.
   */
  flag(flag: Flag, path: readonly string[]): EvaluationResult {
    if (!flag.on) {
      return this.off(flag, null);
    }
    for (const prerequisite of flag.prerequisites) {
      if (!this.prerequisiteMet(prerequisite, path)) {
        return this.off(flag, prerequisite.key);
      }
    }
    for (const target of flag.targets) {
      if (this.targeted(target)) {
        return this.serveIndex(flag, target.variation, 'TARGETING_MATCH', null);
      }
    }
    for (const rule of flag.rules) {
      if (this.allMatch(rule.clauses, [])) {
        return this.serve(flag, rule.serve, 'TARGETING_MATCH', rule.id);
      }
    }
    const isStatic =
      flag.prerequisites.length === 0 && flag.targets.length === 0 && flag.rules.length === 0;
    return this.serve(flag, flag.fallthrough, isStatic ? 'STATIC' : 'DEFAULT', null);
  }

  /**
   * Serves the off variation.
   *
   * @param flag - The flag.
   * @param prerequisiteKey - The unmet prerequisite, when one turned the flag off.
   * @returns A `DISABLED` result.
   */
  private off(flag: Flag, prerequisiteKey: string | null): EvaluationResult {
    const index = flag.offVariation;
    return {
      value: index === null ? null : (flag.variations[index] ?? null),
      variation_index: index,
      reason: 'DISABLED',
      rule_id: null,
      error_code: null,
      prerequisite_key: prerequisiteKey,
    };
  }

  /**
   * Reports whether a prerequisite flag is on and serving the required variation; a missing
   * prerequisite flag is unmet.
   *
   * @param prerequisite - The prerequisite.
   * @param path - The prerequisite chain so far.
   * @returns Whether the prerequisite is met.
   * @throws {@link EvaluationError} `PREREQUISITE_CYCLE` when the chain revisits a flag, or the
   * prerequisite flag's own evaluation failed.
   */
  private prerequisiteMet(prerequisite: Prerequisite, path: readonly string[]): boolean {
    if (path.includes(prerequisite.key)) {
      fail('PREREQUISITE_CYCLE');
    }
    const raw = field(this.flagsByKey, prerequisite.key);
    if (raw === undefined) {
      return false;
    }
    const parsed = parseFlag(raw, this.hashSalt);
    if (!parsed.on) {
      return false;
    }
    const result = this.flag(parsed, [...path, prerequisite.key]);
    return result.variation_index === prerequisite.variation;
  }

  /**
   * Reports whether every clause matches; an empty list matches.
   *
   * @param clauses - The clauses.
   * @param segmentPath - The segments being evaluated around these clauses.
   * @returns Whether all clauses match.
   */
  private allMatch(clauses: readonly Clause[], segmentPath: readonly string[]): boolean {
    return clauses.every((clause) => this.clauseMatches(clause, segmentPath));
  }

  /**
   * Tests one clause. A clause on a context kind or attribute the context lacks, or whose value
   * is null, does not match even when negated. A list attribute matches when any element does.
   *
   * @param clause - The clause.
   * @param segmentPath - The segments being evaluated around this clause.
   * @returns Whether the clause matches.
   */
  private clauseMatches(clause: Clause, segmentPath: readonly string[]): boolean {
    const predicate = clause.predicate;
    if (predicate === null) {
      const matched = clause.segmentKeys.some((key) => this.inSegment(key, segmentPath));
      return matched !== clause.negate;
    }
    const value = this.context.get(clause.contextKind)?.lookup(clause.attribute);
    if (value === undefined) {
      return false;
    }
    const candidates = isList(value) ? value : [value];
    const matched = candidates.some((candidate) => predicate(candidate));
    return matched !== clause.negate;
  }

  /**
   * Reports whether the context is in a segment; a missing segment contains no one. Included
   * keys win over excluded keys, and excluded keys win over rules.
   *
   * @param key - The segment key.
   * @param segmentPath - The segments already being evaluated.
   * @returns Whether the context is in the segment.
   * @throws {@link EvaluationError} `SEGMENT_CYCLE` when segments reference each other in a loop,
   * or `MALFORMED_SEGMENT` when the segment is invalid.
   */
  private inSegment(key: string, segmentPath: readonly string[]): boolean {
    if (segmentPath.includes(key)) {
      fail('SEGMENT_CYCLE');
    }
    const segment = this.segment(key);
    if (segment === null) {
      return false;
    }
    const part = this.context.get(segment.contextKind);
    if (part === undefined) {
      return false;
    }
    if (part.targetingKey !== null) {
      if (segment.included.has(part.targetingKey)) {
        return true;
      }
      if (segment.excluded.has(part.targetingKey)) {
        return false;
      }
    }
    const nested = [...segmentPath, key];
    return segment.rules.some((rule) => this.allMatch(rule.clauses, nested));
  }

  /**
   * Looks up and parses a segment once per evaluation.
   *
   * @param key - The segment key.
   * @returns The segment, or `null` when it is not defined.
   */
  private segment(key: string): Segment | null {
    const cached = this.parsedSegments.get(key);
    if (cached !== undefined) {
      return cached;
    }
    const raw = field(this.segments, key);
    if (raw === undefined) {
      return null;
    }
    const segment = parseSegment(raw, this.hashSalt);
    this.parsedSegments.set(key, segment);
    return segment;
  }

  /**
   * Serves a fixed variation or a rollout.
   *
   * @param flag - The flag.
   * @param serve - What to serve.
   * @param reason - The reason when a fixed variation is served; rollouts report `SPLIT`.
   * @param ruleId - The deciding rule, if any.
   * @returns The result.
   */
  private serve(flag: Flag, serve: Serve, reason: Reason, ruleId: string | null): EvaluationResult {
    if (typeof serve === 'number') {
      return this.serveIndex(flag, serve, reason, ruleId);
    }
    return this.serveIndex(flag, this.bucketed(flag, serve), 'SPLIT', ruleId);
  }

  /**
   * Builds a result serving one variation.
   *
   * @param flag - The flag.
   * @param index - The variation index, already validated.
   * @param reason - The reason.
   * @param ruleId - The deciding rule, if any.
   * @returns The result.
   */
  private serveIndex(
    flag: Flag,
    index: number,
    reason: Reason,
    ruleId: string | null,
  ): EvaluationResult {
    return {
      value: flag.variations[index] ?? null,
      variation_index: index,
      reason,
      rule_id: ruleId,
      error_code: null,
      prerequisite_key: null,
    };
  }

  /**
   * Picks a rollout's variation for the context. Integers bucket as their decimal string.
   *
   * @param flag - The flag.
   * @param rollout - The rollout.
   * @returns The variation index whose bucket range holds the context's bucket.
   * @throws {@link EvaluationError} `BUCKET_BY_MISSING` when the context lacks the bucket-by
   * value, or `INVALID_CONTEXT` when it is neither a string nor an integer.
   */
  private bucketed(flag: Flag, rollout: Rollout): number {
    const value = this.context.get(rollout.contextKind)?.lookup(rollout.bucketBy);
    const point = bucket(flag.key, flag.salt, bucketText(value));
    let upper = 0;
    for (const weighted of rollout.variations) {
      upper += weighted.weight;
      if (point < upper) {
        return weighted.variation;
      }
    }
    return rollout.variations.at(-1)?.variation ?? fail('GENERAL');
  }
}

/**
 * Renders a bucket-by value as the text that is hashed.
 *
 * Integers render as their exact decimal digits, so `1e21` hashes as `1000000000000000000000`
 * just as Python's `str(int)` renders it.
 *
 * @param value - The context's bucket-by value, `undefined` when absent or null.
 * @returns The string itself, or an integer's decimal digits.
 * @throws {@link EvaluationError} `BUCKET_BY_MISSING` when the value is absent, or
 * `INVALID_CONTEXT` when it is neither a string nor an integer.
 */
function bucketText(value: unknown): string {
  if (value === undefined) {
    return fail('BUCKET_BY_MISSING');
  }
  if (typeof value === 'string') {
    return value;
  }
  if (isNumber(value) && Number.isInteger(value)) {
    return BigInt(value).toString();
  }
  return fail('INVALID_CONTEXT');
}

/**
 * Validated, immutable forms of flags, segments and contexts, parsed from untrusted values.
 *
 * @packageDocumentation
 */

import { BUCKET_COUNT } from './bucketing.js';
import { isDigest, valueDigest } from './hashing.js';
import { buildPredicate, isNumber, type Predicate } from './operators.js';
import { EvaluationError, type ErrorCode } from './result.js';
import type { JSONValue } from './types.js';

const DEFAULT_CONTEXT_KIND = 'user';
const TARGETING_KEY_ATTRIBUTE = 'key';
const MULTI_KIND = 'multi';
const SEGMENT_MATCH = 'segment_match';
const HASHABLE_OPS: ReadonlySet<string> = new Set(['eq', 'in']);

/**
 * A JSON object with string keys, as untrusted input arrives.
 */
export type Mapping = Readonly<Record<string, unknown>>;

/**
 * A rollout bucket range's variation.
 */
export interface WeightedIndex {
  /** The variation index served. */
  readonly variation: number;
  /** Its share in thousandths of a percent. */
  readonly weight: number;
}

/**
 * A percentage split over variations.
 */
export interface Rollout {
  /** Distinguishes a rollout from a fixed variation index. */
  readonly kind: 'rollout';
  /** The context kind whose attribute is bucketed. */
  readonly contextKind: string;
  /** The attribute bucketed; `key` means the targeting key. */
  readonly bucketBy: string;
  /** The weighted variations in bucket order; weights sum to 100000. */
  readonly variations: readonly WeightedIndex[];
}

/**
 * What to serve: a fixed variation index or a rollout.
 */
export type Serve = number | Rollout;

/**
 * A parsed clause.
 */
export interface Clause {
  /** The context kind whose attribute is tested. */
  readonly contextKind: string;
  /** The attribute tested; empty for `segment_match`. */
  readonly attribute: string;
  /** Whether a match is inverted. */
  readonly negate: boolean;
  /** The segments tested by `segment_match`; empty otherwise. */
  readonly segmentKeys: readonly string[];
  /** The test applied to one attribute value; `null` for `segment_match`. */
  readonly predicate: Predicate | null;
}

/**
 * An individual target list.
 */
export interface Target {
  /** The context kind whose targeting key is checked. */
  readonly contextKind: string;
  /** The targeting keys served this variation, or their digests when `hashed`. */
  readonly values: ReadonlySet<string>;
  /** Whether `values` holds digests under the snapshot's `hash_salt`. */
  readonly hashed: boolean;
  /** The variation index served. */
  readonly variation: number;
}

/**
 * A parsed targeting rule.
 */
export interface Rule {
  /** The rule's stable id, reported as `rule_id`. */
  readonly id: string;
  /** The clauses, all of which must match. */
  readonly clauses: readonly Clause[];
  /** What the rule serves. */
  readonly serve: Serve;
}

/**
 * A parsed prerequisite.
 */
export interface Prerequisite {
  /** The prerequisite flag's key. */
  readonly key: string;
  /** The variation index the prerequisite flag must serve. */
  readonly variation: number;
}

/**
 * A parsed flag config.
 */
export interface Flag {
  /** The flag key. */
  readonly key: string;
  /** Whether targeting is on. */
  readonly on: boolean;
  /** The bucketing salt. */
  readonly salt: string;
  /** The variation values. */
  readonly variations: readonly JSONValue[];
  /** The index served when off, or `null` to serve nothing. */
  readonly offVariation: number | null;
  /** What is served when no target or rule matches. */
  readonly fallthrough: Serve;
  /** The individual target lists. */
  readonly targets: readonly Target[];
  /** The targeting rules, in order. */
  readonly rules: readonly Rule[];
  /** The prerequisite flags, in order. */
  readonly prerequisites: readonly Prerequisite[];
}

/**
 * A parsed segment rule.
 */
export interface SegmentRule {
  /** The rule's id. */
  readonly id: string;
  /** The clauses, all of which must match. */
  readonly clauses: readonly Clause[];
}

/**
 * A parsed segment.
 */
export interface Segment {
  /** The context kind whose targeting key is listed. */
  readonly contextKind: string;
  /** Targeting keys always in the segment. */
  readonly included: ReadonlySet<string>;
  /** Targeting keys never in the segment unless included. */
  readonly excluded: ReadonlySet<string>;
  /** Rules that put a context in the segment. */
  readonly rules: readonly SegmentRule[];
}

/**
 * Reports whether a value is a JSON object rather than an array, null or a primitive.
 *
 * @param value - The candidate value.
 * @returns Whether the value is a mapping.
 */
export function isMapping(value: unknown): value is Mapping {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * Reports whether a value is a JSON array.
 *
 * @param value - The candidate value.
 * @returns Whether the value is a list.
 */
export function isList(value: unknown): value is readonly unknown[] {
  return Array.isArray(value);
}

/**
 * Reads a mapping's own field; absent and null fields both read as `undefined`.
 *
 * @param mapping - The mapping.
 * @param name - The field name.
 * @returns The value, or `undefined` when absent or null.
 */
export function field(mapping: Mapping, name: string): unknown {
  if (!Object.hasOwn(mapping, name)) {
    return undefined;
  }
  const value = mapping[name];
  return value === null ? undefined : value;
}

/**
 * One kind's part of a context.
 */
export class ContextPart {
  /** The targeting key, if any. */
  readonly targetingKey: string | null;
  /** The custom attributes. */
  readonly attributes: Mapping;

  /**
   * Creates the part.
   *
   * @param targetingKey - The targeting key, if any.
   * @param attributes - The custom attributes.
   */
  constructor(targetingKey: string | null, attributes: Mapping) {
    this.targetingKey = targetingKey;
    this.attributes = attributes;
  }

  /**
   * Reads an attribute; `key` reads the targeting key.
   *
   * @param attribute - The attribute name.
   * @returns The value, or `undefined` when it is absent or null.
   */
  lookup(attribute: string): unknown {
    if (attribute === TARGETING_KEY_ATTRIBUTE) {
      return this.targetingKey ?? undefined;
    }
    return field(this.attributes, attribute);
  }
}

/**
 * Typed accessors over one untrusted mapping, all failing with one error code.
 */
class Fields {
  /** The mapping. */
  readonly data: Mapping;
  /** The error code thrown on a missing or mistyped field. */
  readonly code: ErrorCode;

  /**
   * Wraps a value that must be a mapping.
   *
   * @param value - The candidate value.
   * @param code - The error code for this mapping and its fields.
   * @throws {@link EvaluationError} The value is not a mapping.
   */
  constructor(value: unknown, code: ErrorCode) {
    if (!isMapping(value)) {
      throw new EvaluationError(code);
    }
    this.data = value;
    this.code = code;
  }

  /**
   * Abandons parsing.
   *
   * @throws {@link EvaluationError} Always, with this accessor's code.
   */
  fail(): never {
    throw new EvaluationError(this.code);
  }

  /**
   * Reads a raw field.
   *
   * @param name - The field name.
   * @returns The value, or `undefined` when absent or null.
   */
  get(name: string): unknown {
    return field(this.data, name);
  }

  /**
   * Reads a non-empty string field.
   *
   * @param name - The field name.
   * @param fallback - The value when absent; omit to make the field required.
   * @returns The string.
   */
  string(name: string, fallback?: string): string {
    const value = this.get(name);
    if (value === undefined && fallback !== undefined) {
      return fallback;
    }
    if (typeof value !== 'string' || value === '') {
      return this.fail();
    }
    return value;
  }

  /**
   * Reads a required string field that may be empty.
   *
   * @param name - The field name.
   * @returns The string.
   */
  text(name: string): string {
    const value = this.get(name);
    return typeof value === 'string' ? value : this.fail();
  }

  /**
   * Reads a boolean field.
   *
   * @param name - The field name.
   * @param fallback - The value when absent; omit to make the field required.
   * @returns The boolean.
   */
  boolean(name: string, fallback?: boolean): boolean {
    const value = this.get(name);
    if (value === undefined && fallback !== undefined) {
      return fallback;
    }
    return typeof value === 'boolean' ? value : this.fail();
  }

  /**
   * Reads a required non-negative integer field below an optional limit.
   *
   * @param name - The field name.
   * @param limit - One past the largest allowed value; omit for no upper bound.
   * @returns The integer.
   */
  integer(name: string, limit?: number): number {
    const value = this.get(name);
    if (typeof value !== 'number' || !Number.isInteger(value) || value < 0) {
      return this.fail();
    }
    if (limit !== undefined && value >= limit) {
      return this.fail();
    }
    return value;
  }

  /**
   * Reads a list field.
   *
   * @param name - The field name.
   * @param required - Whether an absent field is an error rather than an empty list.
   * @returns The list's items.
   */
  items(name: string, required = false): readonly unknown[] {
    const value = this.get(name);
    if (value === undefined && !required) {
      return [];
    }
    return isList(value) ? [...value] : this.fail();
  }

  /**
   * Reads an optional list of strings.
   *
   * @param name - The field name.
   * @returns The strings, empty when absent.
   */
  strings(name: string): string[] {
    return this.items(name).map((item) => (typeof item === 'string' ? item : this.fail()));
  }
}

/**
 * Validates and copies a JSON value.
 *
 * @param value - The candidate value.
 * @param code - The error code when it is not JSON.
 * @returns The value as JSON.
 * @throws {@link EvaluationError} The value is not representable as JSON.
 */
function jsonValue(value: unknown, code: ErrorCode): JSONValue {
  if (value === null || typeof value === 'string' || typeof value === 'boolean') {
    return value;
  }
  if (isNumber(value)) {
    return value;
  }
  if (isList(value)) {
    return value.map((item) => jsonValue(item, code));
  }
  if (!isMapping(value)) {
    throw new EvaluationError(code);
  }
  const copy: { [key: string]: JSONValue } = {};
  for (const [key, item] of Object.entries(value)) {
    Object.defineProperty(copy, key, {
      value: jsonValue(item, code),
      enumerable: true,
      writable: true,
      configurable: true,
    });
  }
  return copy;
}

/**
 * Parses a rollout.
 *
 * @param value - The raw rollout.
 * @param variationCount - The number of variations the flag defines.
 * @param code - The error code for malformed input.
 * @returns The rollout.
 */
function parseRollout(value: unknown, variationCount: number, code: ErrorCode): Rollout {
  const fields = new Fields(value, code);
  const weighted = fields.items('variations', true).map((item): WeightedIndex => {
    const entry = new Fields(item, code);
    return {
      variation: entry.integer('variation', variationCount),
      weight: entry.integer('weight', BUCKET_COUNT + 1),
    };
  });
  if (weighted.reduce((total, entry) => total + entry.weight, 0) !== BUCKET_COUNT) {
    fields.fail();
  }
  return {
    kind: 'rollout',
    contextKind: fields.string('context_kind', DEFAULT_CONTEXT_KIND),
    bucketBy: fields.string('bucket_by', TARGETING_KEY_ATTRIBUTE),
    variations: weighted,
  };
}

/**
 * Parses the exactly-one-of `variation` or `rollout` fields.
 *
 * @param fields - The rule or fallthrough.
 * @param variationCount - The number of variations the flag defines.
 * @returns The fixed variation index, or the rollout.
 */
function parseServe(fields: Fields, variationCount: number): Serve {
  const hasVariation = fields.get('variation') !== undefined;
  const hasRollout = fields.get('rollout') !== undefined;
  if (hasVariation === hasRollout) {
    fields.fail();
  }
  if (hasVariation) {
    return fields.integer('variation', variationCount);
  }
  return parseRollout(fields.get('rollout'), variationCount, fields.code);
}

/**
 * Reads a hashed list of digests, which needs the snapshot's salt to be matched.
 *
 * @param fields - The target or clause.
 * @param hashSalt - The snapshot's `hash_salt`, if it has one.
 * @returns The digests.
 */
function parseDigests(fields: Fields, hashSalt: string | null): ReadonlySet<string> {
  const values = fields.items('values', true);
  if (hashSalt === null) {
    return fields.fail();
  }
  return new Set(values.map((item) => (isDigest(item) ? item : fields.fail())));
}

/**
 * Builds the predicate of a hashed `eq` or `in` clause.
 *
 * @param op - The operator.
 * @param fields - The clause.
 * @param hashSalt - The snapshot's `hash_salt`, if it has one.
 * @returns A predicate true when the attribute's digest is one of the clause's digests.
 */
function hashedPredicate(op: string, fields: Fields, hashSalt: string | null): Predicate {
  if (!HASHABLE_OPS.has(op)) {
    return fields.fail();
  }
  const digests = parseDigests(fields, hashSalt);
  if (op === 'eq' && fields.items('values').length !== 1) {
    return fields.fail();
  }
  const salt = hashSalt ?? '';
  return (attribute) => {
    const digest = valueDigest(salt, attribute);
    return digest !== null && digests.has(digest);
  };
}

/**
 * Parses a clause and compiles its predicate.
 *
 * @param value - The raw clause.
 * @param code - The error code for malformed input.
 * @param hashSalt - The snapshot's `hash_salt`, which hashed clauses need.
 * @returns The clause.
 */
function parseClause(value: unknown, code: ErrorCode, hashSalt: string | null): Clause {
  const fields = new Fields(value, code);
  const op = fields.string('op');
  const values = fields.items('values', true);
  const contextKind = fields.string('context_kind', DEFAULT_CONTEXT_KIND);
  const negate = fields.boolean('negate', false);
  if (fields.boolean('hashed', false)) {
    return {
      contextKind,
      attribute: fields.string('attribute'),
      negate,
      segmentKeys: [],
      predicate: hashedPredicate(op, fields, hashSalt),
    };
  }
  if (op === SEGMENT_MATCH) {
    return {
      contextKind,
      attribute: '',
      negate,
      segmentKeys: fields.strings('values'),
      predicate: null,
    };
  }
  return {
    contextKind,
    attribute: fields.string('attribute'),
    negate,
    segmentKeys: [],
    predicate: buildPredicate(op, values, code),
  };
}

/**
 * Parses a rule's required clause list.
 *
 * @param fields - The rule.
 * @param hashSalt - The snapshot's `hash_salt`, if it has one.
 * @returns The clauses.
 */
function parseClauses(fields: Fields, hashSalt: string | null): Clause[] {
  return fields.items('clauses', true).map((item) => parseClause(item, fields.code, hashSalt));
}

/**
 * Requires rule ids to be unique within their list.
 *
 * @param ids - The ids.
 * @param fields - The owning flag or segment, for its error code.
 */
function requireUniqueIds(ids: readonly string[], fields: Fields): void {
  if (new Set(ids).size !== ids.length) {
    fields.fail();
  }
}

/**
 * Validates a flag config in full.
 *
 * @param value - The raw flag config.
 * @param hashSalt - The snapshot's `hash_salt`, which hashed targets and clauses need.
 * @returns The flag.
 * @throws {@link EvaluationError} `MALFORMED_FLAG` when any part of the flag is invalid.
 */
export function parseFlag(value: unknown, hashSalt: string | null = null): Flag {
  const code: ErrorCode = 'MALFORMED_FLAG';
  const fields = new Fields(value, code);
  const variations = fields.items('variations', true).map((item) => jsonValue(item, code));
  if (variations.length === 0) {
    fields.fail();
  }
  const count = variations.length;
  const offVariation =
    fields.get('off_variation') === undefined ? null : fields.integer('off_variation', count);
  const targets = fields.items('targets').map((item): Target => {
    const target = new Fields(item, code);
    const hashed = target.boolean('hashed', false);
    return {
      contextKind: target.string('context_kind', DEFAULT_CONTEXT_KIND),
      values: hashed ? parseDigests(target, hashSalt) : new Set(target.strings('values')),
      hashed,
      variation: target.integer('variation', count),
    };
  });
  const rules = fields.items('rules').map((item): Rule => {
    const rule = new Fields(item, code);
    return {
      id: rule.string('id'),
      clauses: parseClauses(rule, hashSalt),
      serve: parseServe(rule, count),
    };
  });
  requireUniqueIds(
    rules.map((rule) => rule.id),
    fields,
  );
  const prerequisites = fields.items('prerequisites').map((item): Prerequisite => {
    const prerequisite = new Fields(item, code);
    return { key: prerequisite.string('key'), variation: prerequisite.integer('variation') };
  });
  return {
    key: fields.string('key'),
    on: fields.boolean('on'),
    salt: fields.text('salt'),
    variations,
    offVariation,
    fallthrough: parseServe(new Fields(fields.get('fallthrough'), code), count),
    targets,
    rules,
    prerequisites,
  };
}

/**
 * Validates a segment in full.
 *
 * @param value - The raw segment.
 * @param hashSalt - The snapshot's `hash_salt`, which hashed clauses need.
 * @returns The segment.
 * @throws {@link EvaluationError} `MALFORMED_SEGMENT` when any part of the segment is invalid.
 */
export function parseSegment(value: unknown, hashSalt: string | null = null): Segment {
  const code: ErrorCode = 'MALFORMED_SEGMENT';
  const fields = new Fields(value, code);
  const rules = fields.items('rules').map((item): SegmentRule => {
    const rule = new Fields(item, code);
    return { id: rule.string('id'), clauses: parseClauses(rule, hashSalt) };
  });
  requireUniqueIds(
    rules.map((rule) => rule.id),
    fields,
  );
  return {
    contextKind: fields.string('context_kind', DEFAULT_CONTEXT_KIND),
    included: new Set(fields.strings('included')),
    excluded: new Set(fields.strings('excluded')),
    rules,
  };
}

/**
 * Parses one kind's part of a context.
 *
 * @param value - The raw part, with optional `targetingKey` and `attributes`.
 * @returns The part.
 */
function parseContextPart(value: unknown): ContextPart {
  const fields = new Fields(value, 'INVALID_CONTEXT');
  const targetingKey =
    fields.get('targetingKey') === undefined ? null : fields.text('targetingKey');
  const attributes = fields.get('attributes');
  if (attributes === undefined) {
    return new ContextPart(targetingKey, {});
  }
  return new ContextPart(targetingKey, new Fields(attributes, 'INVALID_CONTEXT').data);
}

/**
 * Validates a single-kind or multi-kind context.
 *
 * @param value - The raw context.
 * @returns The context's parts keyed by kind.
 * @throws {@link EvaluationError} `INVALID_CONTEXT` when the context is invalid.
 */
export function parseContext(value: unknown): ReadonlyMap<string, ContextPart> {
  const fields = new Fields(value, 'INVALID_CONTEXT');
  const kind = fields.string('kind', DEFAULT_CONTEXT_KIND);
  if (kind !== MULTI_KIND) {
    return new Map([[kind, parseContextPart(value)]]);
  }
  const contexts = new Fields(fields.get('contexts'), 'INVALID_CONTEXT').data;
  const kinds = Object.keys(contexts);
  if (kinds.length === 0 || kinds.includes(MULTI_KIND) || kinds.includes('')) {
    fields.fail();
  }
  return new Map(kinds.map((partKind) => [partKind, parseContextPart(contexts[partKind])]));
}

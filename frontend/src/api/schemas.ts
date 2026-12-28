/**
 * Schemas for the Flagvane management API: every response is parsed through
 * one of these at the boundary, and the request bodies are typed from them.
 * They mirror the Pydantic models in `backend/app/models.py`.
 */

import { z } from 'zod';

/** A project, environment, flag or tag key, as `KEY_PATTERN` in the backend. */
export const KEY_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;

/** The most tags a flag may carry. */
export const MAX_TAGS = 50;

/** A resource key. */
export const resourceKeySchema = z.string().regex(KEY_PATTERN, {
  message:
    'Start with a letter or digit, then use only letters, digits, dots, underscores and hyphens, up to 128 characters.',
});

/** Flag keys the console's own pages use, as `RESERVED_FLAG_KEYS` in the backend. */
const RESERVED_FLAG_KEYS: ReadonlySet<string> = new Set(['archived', 'new']);

/** The key of a flag being created: a resource key that names no console page in any letter case. */
export const newFlagKeySchema = resourceKeySchema.refine(
  (key) => !RESERVED_FLAG_KEYS.has(key.toLowerCase()),
  { message: 'This key is reserved. Choose another key.' },
);

/** A human readable name: 1 to 200 characters once trimmed. */
export const nameSchema = z
  .string()
  .trim()
  .min(1, { message: 'Enter a name.' })
  .max(200, { message: 'Use at most 200 characters.' });

/** A free-form description of at most 2000 characters. */
export const descriptionSchema = z.string().max(2000, { message: 'Use at most 2000 characters.' });

/** A version counter, starting at 1. */
export const versionSchema = z.number().int().min(1);

/** A variation index. */
const variationIndexSchema = z.number().int().min(0);

/** What a flag serves. */
export const flagKindSchema = z.enum(['boolean', 'string', 'number', 'json']);

/** One of {@link flagKindSchema}. */
export type FlagKind = z.infer<typeof flagKindSchema>;

/** A timestamp in ISO 8601 with an offset. */
const timestampSchema = z.iso.datetime({ offset: true });

/** The fields every project, environment and flag carries. */
const resourceShape = {
  key: resourceKeySchema,
  name: z.string(),
  description: z.string(),
  version: versionSchema,
  archived: z.boolean(),
  created_at: timestampSchema,
  updated_at: timestampSchema,
};

/** A project: the flags of one product, shared across its environments. */
export const projectSchema = z.object(resourceShape);

/** A parsed {@link projectSchema}. */
export type Project = z.infer<typeof projectSchema>;

/** An environment of a project. */
export const environmentSchema = z.object({
  ...resourceShape,
  project_key: resourceKeySchema,
});

/** A parsed {@link environmentSchema}. */
export type Environment = z.infer<typeof environmentSchema>;

/** One value a flag can serve. */
export const variationSchema = z.object({
  value: z.json(),
  name: z.string().max(200),
  description: descriptionSchema,
});

/** A parsed {@link variationSchema}. */
export type Variation = z.infer<typeof variationSchema>;

/** The variations a flag serves while on and while off. */
export const flagDefaultsSchema = z.object({
  on_variation: variationIndexSchema,
  off_variation: variationIndexSchema,
});

/** A flag. */
export const flagSchema = z.object({
  ...resourceShape,
  project_key: resourceKeySchema,
  kind: flagKindSchema,
  variations: z.array(variationSchema).min(1),
  defaults: flagDefaultsSchema,
  client_side: z.boolean(),
  tags: z.array(resourceKeySchema),
  salt: z.string().min(1),
});

/** A parsed {@link flagSchema}. */
export type Flag = z.infer<typeof flagSchema>;

/** A clause operator, as `Operator` in the evaluation engine. */
export const operatorSchema = z.enum([
  'eq',
  'in',
  'contains',
  'starts_with',
  'ends_with',
  'matches',
  'lt',
  'lte',
  'gt',
  'gte',
  'semver_eq',
  'semver_lt',
  'semver_lte',
  'semver_gt',
  'semver_gte',
  'before',
  'after',
  'segment_match',
]);

/** A condition on one context attribute. */
const clauseSchema = z.object({
  attribute: z.string().min(1).nullable(),
  context_kind: z.string().min(1).nullable(),
  op: operatorSchema,
  values: z.array(z.json()),
  negate: z.boolean(),
});

/** A percentage rollout across variations, in thousandths of a percent. */
const rolloutSchema = z.object({
  variations: z
    .array(
      z.object({ variation: variationIndexSchema, weight: z.number().int().min(0).max(100_000) }),
    )
    .min(1),
  bucket_by: z.string().min(1).nullable(),
  context_kind: z.string().min(1).nullable(),
});

/** Exactly one of a fixed variation or a rollout. */
const serveShape = {
  variation: variationIndexSchema.nullable(),
  rollout: rolloutSchema.nullable(),
};

/** How a flag serves in one environment. */
export const targetingSchema = z.object({
  off_variation: variationIndexSchema.nullable(),
  fallthrough: z.object(serveShape),
  targets: z.array(
    z.object({
      values: z.array(z.string()),
      variation: variationIndexSchema,
      context_kind: z.string().min(1).nullable(),
    }),
  ),
  rules: z.array(
    z.object({ ...serveShape, id: z.string().min(1), clauses: z.array(clauseSchema) }),
  ),
  prerequisites: z.array(z.object({ key: z.string().min(1), variation: variationIndexSchema })),
});

/** A parsed {@link targetingSchema}. */
export type Targeting = z.infer<typeof targetingSchema>;

/** A flag's configuration in one environment. */
export const flagEnvironmentSchema = z.object({
  project_key: resourceKeySchema,
  environment_key: resourceKeySchema,
  flag_key: resourceKeySchema,
  on: z.boolean(),
  targeting: targetingSchema,
  version: z.number().int().min(0),
  updated_at: timestampSchema.nullable(),
});

/** A parsed {@link flagEnvironmentSchema}. */
export type FlagEnvironment = z.infer<typeof flagEnvironmentSchema>;

/**
 * Builds the schema of one page of a list route.
 *
 * @param item - The schema of one item.
 * @returns The page schema.
 */
function pageSchema<T extends z.ZodType>(item: T) {
  return z.object({ items: z.array(item), cursor: z.string().nullable() });
}

/** One page of projects. */
export const projectPageSchema = pageSchema(projectSchema);

/** One page of environments. */
export const environmentPageSchema = pageSchema(environmentSchema);

/** One page of flags. */
export const flagPageSchema = pageSchema(flagSchema);

/** One page of a list route. */
export interface Page<T> {
  /** The page's items. */
  items: T[];
  /** Pass back for the next page; null when there are no more. */
  cursor: string | null;
}

/** An org slug: 3 to 40 lowercase letters, digits and inner hyphens. */
export const ORG_SLUG_PATTERN = /^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$/;

/** The longest org slug. */
export const MAX_ORG_SLUG_LENGTH = 40;

/** The body creating an org. */
export const orgCreateSchema = z.object({
  name: nameSchema,
  slug: z.string().regex(ORG_SLUG_PATTERN, {
    message: 'Use 3 to 40 lowercase letters, digits and inner hyphens.',
  }),
});

/** A parsed {@link orgCreateSchema}. */
export type OrgCreate = z.infer<typeof orgCreateSchema>;

/** The body creating a project or an environment. */
export const resourceCreateSchema = z.object({
  key: resourceKeySchema,
  name: nameSchema,
  description: descriptionSchema,
});

/** A parsed {@link resourceCreateSchema}. */
export type ResourceCreate = z.infer<typeof resourceCreateSchema>;

/** The body updating a project's or an environment's name or description. */
export interface ResourceUpdate {
  /** The version being replaced. */
  version: number;
  /** The new name, or omitted to keep it. */
  name?: string;
  /** The new description, or omitted to keep it. */
  description?: string;
}

/** The body saving a project's or an environment's edit form: its details and the version they replace. */
export const projectUpdateSchema = z.object({
  version: versionSchema,
  name: nameSchema,
  description: descriptionSchema,
});

/** The body creating a flag. */
export const flagCreateSchema = z.object({
  key: newFlagKeySchema,
  name: nameSchema,
  description: descriptionSchema,
  kind: flagKindSchema,
  variations: z.array(variationSchema).min(1).max(100),
  defaults: flagDefaultsSchema,
  client_side: z.boolean(),
  tags: z.array(resourceKeySchema).max(MAX_TAGS),
});

/** A parsed {@link flagCreateSchema}. */
export type FlagCreate = z.infer<typeof flagCreateSchema>;

/** The body updating a flag; every field but the version may be omitted. */
export const flagUpdateSchema = z.object({
  version: versionSchema,
  name: nameSchema.optional(),
  description: descriptionSchema.optional(),
  client_side: z.boolean().optional(),
  tags: z.array(resourceKeySchema).max(MAX_TAGS).optional(),
});

/** A parsed {@link flagUpdateSchema}. */
export type FlagUpdate = z.infer<typeof flagUpdateSchema>;

/** The body replacing a flag's configuration in one environment. */
export interface FlagEnvironmentUpdate {
  /** The version last read, 0 for a configuration never saved. */
  version: number;
  /** Whether the flag is on. */
  on: boolean;
  /** How it serves. */
  targeting: Targeting;
}

/** What an SDK key may read: a server key reads every flag, a client key only client-side ones. */
export const sdkKeyKindSchema = z.enum(['server', 'client']);

/** One of {@link sdkKeyKindSchema}. */
export type SdkKeyKind = z.infer<typeof sdkKeyKindSchema>;

/** An SDK key's id, the handle that revokes it: never the secret or its hash. */
export const SDK_KEY_ID_PATTERN = /^[0-9a-f]{32}$/;

/**
 * An SDK key as listed. It has no secret field, and parsing strips one if a
 * response ever carried it, so no list or cached key can hold the secret.
 */
export const sdkKeySchema = z.object({
  id: z.string().regex(SDK_KEY_ID_PATTERN),
  kind: sdkKeyKindSchema,
  name: z.string(),
  prefix: z.string(),
  project_key: resourceKeySchema,
  environment_key: resourceKeySchema,
  created_at: timestampSchema,
  created_by: z.string().nullable(),
  revoked_at: timestampSchema.nullable(),
});

/** A parsed {@link sdkKeySchema}. */
export type SdkKey = z.infer<typeof sdkKeySchema>;

/**
 * A freshly minted SDK key: the flat wire body split into the listable key and
 * its one-time secret, so the key can be stored or cached without the secret.
 */
export const mintedSdkKeySchema = sdkKeySchema
  .extend({ secret: z.string().min(1) })
  .transform(({ secret, ...sdkKey }) => ({ sdk_key: sdkKey, secret }));

/** A parsed {@link mintedSdkKeySchema}. */
export interface MintedSdkKey {
  /** The key as it will be listed, without its secret. */
  sdk_key: SdkKey;
  /** The key itself, shown once: only its hash is stored, so it cannot be read again. */
  secret: string;
}

/** One page of an environment's SDK keys, revoked ones included, oldest first. */
export const sdkKeyPageSchema = pageSchema(sdkKeySchema);

/** The body minting an SDK key. */
export const sdkKeyCreateSchema = z.object({
  kind: sdkKeyKindSchema,
  name: nameSchema,
});

/** A parsed {@link sdkKeyCreateSchema}. */
export type SdkKeyCreate = z.infer<typeof sdkKeyCreateSchema>;

/** The most top-level attributes an evaluation context may carry. */
export const MAX_CONTEXT_ATTRIBUTES = 200;

/** The body evaluating one flag for one context. */
export const evaluationRequestSchema = z.object({
  flag_key: resourceKeySchema,
  context: z
    .record(z.string(), z.json())
    .refine((context) => Object.keys(context).length <= MAX_CONTEXT_ATTRIBUTES, {
      message: `Use at most ${String(MAX_CONTEXT_ATTRIBUTES)} context attributes.`,
    }),
});

/** A parsed {@link evaluationRequestSchema}. */
export type EvaluationRequest = z.infer<typeof evaluationRequestSchema>;

/** The OpenFeature resolution reason of an evaluation. */
export const evaluationReasonSchema = z.enum([
  'STATIC',
  'TARGETING_MATCH',
  'SPLIT',
  'DISABLED',
  'DEFAULT',
  'ERROR',
]);

/** One of {@link evaluationReasonSchema}. */
export type EvaluationReason = z.infer<typeof evaluationReasonSchema>;

/** Why an evaluation failed, set only when the reason is `ERROR`. */
export const evaluationErrorCodeSchema = z.enum([
  'MALFORMED_FLAG',
  'MALFORMED_SEGMENT',
  'INVALID_CONTEXT',
  'BUCKET_BY_MISSING',
  'PREREQUISITE_CYCLE',
  'SEGMENT_CYCLE',
  'GENERAL',
]);

/** One of {@link evaluationErrorCodeSchema}. */
export type EvaluationErrorCode = z.infer<typeof evaluationErrorCodeSchema>;

/** The result of evaluating one flag, as the SDKs' local evaluation would return it. */
export const evaluationSchema = z.object({
  flag_key: z.string(),
  value: z.json(),
  variation_index: variationIndexSchema.nullable(),
  reason: evaluationReasonSchema,
  rule_id: z.string().nullable(),
  error_code: evaluationErrorCodeSchema.nullable(),
  prerequisite_key: z.string().nullable(),
  flag_version: z.number().int().min(0),
});

/** A parsed {@link evaluationSchema}. */
export type Evaluation = z.infer<typeof evaluationSchema>;

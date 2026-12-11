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
export const resourceKeySchema = z.string().regex(KEY_PATTERN);

/** A human readable name: 1 to 200 characters once trimmed. */
export const nameSchema = z.string().trim().min(1).max(200);

/** A free-form description of at most 2000 characters. */
export const descriptionSchema = z.string().max(2000);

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

/** The body creating a flag. */
export const flagCreateSchema = z.object({
  key: resourceKeySchema,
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

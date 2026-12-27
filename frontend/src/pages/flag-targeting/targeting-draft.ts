/**
 * The unsaved copy of a flag's configuration in one environment, and the
 * checks it passes before it is sent.
 */

import type { Flag, FlagEnvironment, FlagEnvironmentUpdate, Targeting } from '../../api/schemas';
import { issueFieldErrors, type FieldErrors } from '../../components/field-errors';

/** One individual target: the context keys served a chosen variation. */
export type Target = Targeting['targets'][number];

/** Edits not saved yet, with the configuration they were started from. */
export interface TargetingDraft {
  /** The configuration the edits replace. */
  base: FlagEnvironment;
  /** Whether the flag is on. */
  on: boolean;
  /** How the flag serves. */
  targeting: Targeting;
}

/** The most individual targets the API accepts. */
const MAX_TARGETS = 500;

/** The most context keys the API accepts in one target. */
const MAX_TARGET_VALUES = 10_000;

/** The context kind the evaluation engine reads a target without one as. */
const DEFAULT_CONTEXT_KIND = 'user';

/** The longest variation value a label spells out, in characters. */
const MAX_VALUE_LABEL = 40;

/**
 * Starts a draft holding a configuration unchanged.
 *
 * @param config - The configuration as last read.
 * @returns The draft.
 */
export function startDraft(config: FlagEnvironment): TargetingDraft {
  return { base: config, on: config.on, targeting: config.targeting };
}

/**
 * Tells whether a draft differs from the configuration it was started from.
 *
 * @param draft - The draft.
 * @returns Whether there is anything to save.
 */
export function isChanged({ base, on, targeting }: TargetingDraft): boolean {
  return on !== base.on || JSON.stringify(targeting) !== JSON.stringify(base.targeting);
}

/**
 * Builds the request saving a draft. Blank lines and the spaces around keys
 * are dropped from the targets that were edited; the others are sent exactly
 * as they were read.
 *
 * @param draft - The draft.
 * @returns The request's body.
 */
export function draftUpdate({ base, on, targeting }: TargetingDraft): FlagEnvironmentUpdate {
  return {
    version: base.version,
    on,
    targeting: {
      ...targeting,
      targets: targeting.targets.map((target) =>
        base.targeting.targets.includes(target)
          ? target
          : {
              ...target,
              values: target.values.map((value) => value.trim()).filter((value) => value !== ''),
            },
      ),
    },
  };
}

/**
 * Names the context kind a target's keys belong to.
 *
 * @param target - The target.
 * @returns The kind.
 */
export function targetKind(target: Target): string {
  return target.context_kind ?? DEFAULT_CONTEXT_KIND;
}

/**
 * Finds the first problem with the context keys of each target. A key may be
 * targeted once per context kind, because only its first target ever serves.
 *
 * @param targets - The targets.
 * @returns The problems, located under the targeting.
 */
function targetKeyProblems(targets: readonly Target[]): { path: PropertyKey[]; message: string }[] {
  const owners = new Map<string, number>();
  return targets.flatMap((target, position) => {
    const path = ['targeting', 'targets', position, 'values'];
    if (target.values.length === 0) {
      return [{ path, message: 'Enter at least one context key.' }];
    }
    if (target.values.length > MAX_TARGET_VALUES) {
      return [{ path, message: `Enter at most ${MAX_TARGET_VALUES.toLocaleString()} keys.` }];
    }
    return target.values.flatMap((value) => {
      const identity = JSON.stringify([targetKind(target), value]);
      const owner = owners.get(identity);
      if (owner === undefined) {
        owners.set(identity, position);
        return [];
      }
      const message =
        owner === position
          ? `${value} is listed more than once.`
          : `${value} is already in target ${String(owner + 1)}.`;
      return [{ path, message }];
    });
  });
}

/**
 * Checks targeting the way the API does, naming fields by the same paths, and
 * that no context key is targeted twice.
 *
 * @param targeting - The targeting about to be saved.
 * @param count - How many variations the flag has.
 * @returns The first problem of each field.
 */
export function targetingProblems(targeting: Targeting, count: number): FieldErrors {
  const { off_variation: off, fallthrough, targets } = targeting;
  const indexes: { path: PropertyKey[]; index: number | null }[] = [
    { path: ['targeting', 'off_variation'], index: off },
    { path: ['targeting', 'fallthrough', 'variation'], index: fallthrough.variation },
    ...targets.map(({ variation }, position) => ({
      path: ['targeting', 'targets', position, 'variation'],
      index: variation,
    })),
  ];
  return issueFieldErrors([
    ...indexes
      .filter(({ index }) => index !== null && index >= count)
      .map(({ path }) => ({ path, message: 'Choose one of the flag’s variations.' })),
    ...(targets.length > MAX_TARGETS
      ? [
          {
            path: ['targeting', 'targets'],
            message: `Add at most ${String(MAX_TARGETS)} targets.`,
          },
        ]
      : []),
    ...targetKeyProblems(targets),
  ]);
}

/**
 * Finds the problem of a field, or of anything inside it.
 *
 * @param errors - The messages by field path.
 * @param path - The field's path.
 * @returns The first message, or `undefined` when the field has none.
 */
export function errorAt(errors: FieldErrors, path: string): string | undefined {
  return Object.entries(errors).find(
    ([field]) => field === path || field.startsWith(`${path}.`),
  )?.[1];
}

/** The paths the editors show an error beside, with everything inside them. */
const EDITED_PATHS = ['off_variation', 'fallthrough', 'targets'].map((name) => `targeting.${name}`);

/**
 * Lists the problems no editor on the page shows beside a field.
 *
 * @param errors - The messages by field path.
 * @returns The messages, each once.
 */
export function unplacedErrors(errors: FieldErrors): string[] {
  const messages = Object.entries(errors)
    .filter(
      ([field]) => !EDITED_PATHS.some((path) => field === path || field.startsWith(`${path}.`)),
    )
    .flatMap(([, message]) => message ?? []);
  return [...new Set(messages)];
}

/**
 * Words a variation: its name with its value, or the value alone.
 *
 * @param variation - The variation.
 * @returns The label.
 */
export function variationLabel({ name, value }: Flag['variations'][number]): string {
  const text = JSON.stringify(value);
  const short = text.length > MAX_VALUE_LABEL ? `${text.slice(0, MAX_VALUE_LABEL)}…` : text;
  return name === null || name === '' ? short : `${name} (${short})`;
}

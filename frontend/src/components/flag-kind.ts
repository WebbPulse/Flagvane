/**
 * How the console names each flag kind.
 */

import type { FlagKind } from '../api/schemas';

/** The display name of each flag kind. */
const FLAG_KIND_LABELS: Readonly<Record<FlagKind, string>> = {
  boolean: 'Boolean',
  string: 'String',
  number: 'Number',
  json: 'JSON',
};

/**
 * Names a flag kind for display, leaving the stored value unchanged.
 *
 * @param kind - The stored kind.
 * @returns The display name.
 */
export function formatFlagKind(kind: FlagKind): string {
  return FLAG_KIND_LABELS[kind];
}

/**
 * The editable fields a flag's create and edit forms share, and their parsing.
 */

import type { Flag } from '../api/schemas';

/** The raw values of the shared flag fields, as the form holds them. */
export interface FlagFieldValues {
  /** The flag's name. */
  name: string;
  /** The flag's description. */
  description: string;
  /** The tags, comma or whitespace separated. */
  tags: string;
  /** Whether client-side SDK keys may read the flag. */
  clientSide: boolean;
}

/** Empty values, for a new flag. */
export const EMPTY_FLAG_FIELDS: FlagFieldValues = {
  name: '',
  description: '',
  tags: '',
  clientSide: false,
};

/**
 * Splits the tags field into tags, dropping empty entries and repeats.
 *
 * @param tags - The raw field.
 * @returns The tags, in the order first written.
 */
export function parseTags(tags: string): string[] {
  return [...new Set(tags.split(/[\s,]+/).filter((tag) => tag !== ''))];
}

/**
 * Builds the field values of an existing flag.
 *
 * @param flag - The flag.
 * @returns Its values.
 */
export function flagFieldValues(flag: Flag): FlagFieldValues {
  return {
    name: flag.name,
    description: flag.description,
    tags: flag.tags.join(', '),
    clientSide: flag.client_side,
  };
}

/**
 * Renders a schema failure as one sentence per problem, naming the field.
 *
 * @param issues - The schema's issues.
 * @returns The messages.
 */
export function issueMessages(
  issues: readonly { path: readonly PropertyKey[]; message: string }[],
): string[] {
  return issues.map((issue) => {
    const field = issue.path.map(String).join('.');
    return field === '' ? issue.message : `${field}: ${issue.message}`;
  });
}

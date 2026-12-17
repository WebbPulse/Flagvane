/**
 * Suggesting an org slug from the name the user types.
 */

import { MAX_ORG_SLUG_LENGTH } from '../api/schemas';

/**
 * Suggests an org slug from its name: lowercase letters and digits, with
 * every other run of characters turned into one inner hyphen.
 *
 * @param name - The org's display name.
 * @returns The suggested slug, which may still be too short to be valid.
 */
export function slugFromName(name: string): string {
  return name
    .toLowerCase()
    .replaceAll(/[^a-z0-9]+/g, '-')
    .replaceAll(/^-+|-+$/g, '')
    .slice(0, MAX_ORG_SLUG_LENGTH)
    .replace(/-+$/, '');
}

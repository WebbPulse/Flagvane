/**
 * Rules about environments that the console applies across pages.
 */

import type { Environment } from '../api/schemas';

/** Environment keys that always mean production. */
const PRODUCTION_KEYS: ReadonlySet<string> = new Set(['production', 'prod', 'live']);

/** Environment names that read as production. */
const PRODUCTION_NAME = /(?:^|\s)(?:production|prod|live)(?:\s|$)/i;

/**
 * Tells whether an environment serves production traffic, by its key or its
 * name, so changes to it can be marked and confirmed.
 *
 * @param environment - The environment's key and name.
 * @returns Whether it is production.
 */
export function isProductionEnvironment(environment: Pick<Environment, 'key' | 'name'>): boolean {
  return (
    PRODUCTION_KEYS.has(environment.key.toLowerCase()) || PRODUCTION_NAME.test(environment.name)
  );
}

/**
 * The page registry's navigation entries, as the header uses them.
 */

import { consoleNav } from '../../pages/registry';
import type { ConsoleNavEntries } from './nav-links';

/**
 * Reads the registry's entries. The registry finishes loading after the
 * modules its pages share, so it is read while rendering, not on import.
 *
 * @returns The org and project entries.
 */
export function consoleNavEntries(): ConsoleNavEntries {
  return { org: consoleNav('org'), project: consoleNav('project') };
}

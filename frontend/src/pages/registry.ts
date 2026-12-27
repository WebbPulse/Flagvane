/**
 * The console's pages: every `page.ts` module under `pages/`, checked when the
 * console loads.
 *
 * @packageDocumentation
 */

import {
  loadPages,
  navEntries,
  type NavEntry,
  type PageScope,
  type RegisteredPage,
} from './console-page';

/** Every page the console routes, sorted by module path. */
export const CONSOLE_PAGES: readonly RegisteredPage[] = loadPages(
  import.meta.glob<unknown>('./**/page.ts', { eager: true }),
);

/**
 * Lists the navigation links of one scope's registered pages.
 *
 * @param scope - The scope whose links to list.
 * @returns The links, by section, then order, then label.
 */
export function consoleNav(scope: PageScope): readonly NavEntry[] {
  return navEntries(CONSOLE_PAGES, scope);
}

/**
 * Turns the page registry's navigation entries into links for the org and
 * project in the URL, and finds the same section in another org or project.
 */

import { isOrgId } from '@webbpulse/tenancy';
import { generatePath, matchPath } from 'react-router-dom';

import type { NavEntry } from '../../pages/console-page';
import { orgPath, projectPath } from '../../routes';

/** The org and project a URL is scoped to. */
export interface ConsoleScope {
  /** The org id, when the URL names a well-formed one. */
  org: string | undefined;
  /** The project key, when the URL names one inside the org. */
  project: string | undefined;
}

/** The navigation entries of the scopes a signed-in visitor moves between. */
export interface ConsoleNavEntries {
  /** The entries of an org's own pages. */
  org: readonly NavEntry[];
  /** The entries of a project's pages. */
  project: readonly NavEntry[];
}

/** One link of the console's navigation. */
export interface NavLinkItem {
  /** The link text. */
  label: string;
  /** The group of links it belongs to. */
  section: string;
  /** Where it goes. */
  to: string;
  /** Whether the page open now belongs to it. */
  current: boolean;
}

/**
 * Reads the org and project from a URL path.
 *
 * @param pathname - The URL path.
 * @returns The scope.
 */
export function consoleScope(pathname: string): ConsoleScope {
  const org = matchPath('/orgs/:org/*', pathname)?.params.org;
  if (org === undefined || !isOrgId(org)) {
    return { org: undefined, project: undefined };
  }
  return { org, project: matchPath('/orgs/:org/projects/:project/*', pathname)?.params.project };
}

/**
 * Finds the entry a URL path belongs to: the one with the longest pattern the
 * path is at or below, so a flag's page belongs to the flag list.
 *
 * @param entries - The candidates.
 * @param pathname - The URL path.
 * @returns The entry, or undefined when the path is under none.
 */
function currentEntry(entries: readonly NavEntry[], pathname: string): NavEntry | undefined {
  return entries
    .filter(({ pattern }) => matchPath({ path: pattern, end: false }, pathname) !== null)
    .reduce<NavEntry | undefined>(
      (longest, entry) =>
        longest === undefined || entry.pattern.length > longest.pattern.length ? entry : longest,
      undefined,
    );
}

/**
 * Lists the links for a URL path: the project's inside one, then the org's.
 *
 * @param entries - The registry's entries.
 * @param pathname - The URL path.
 * @returns The links, in the registry's order; none outside an org.
 */
export function navLinks(entries: ConsoleNavEntries, pathname: string): readonly NavLinkItem[] {
  const { org, project } = consoleScope(pathname);
  if (org === undefined) {
    return [];
  }
  const shown = project === undefined ? entries.org : [...entries.project, ...entries.org];
  const current = currentEntry(shown, pathname);
  return shown.map((entry) => ({
    label: entry.label,
    section: entry.section,
    to: generatePath(entry.pattern, { org, project: project ?? null }),
    current: entry === current,
  }));
}

/**
 * Where switching to another org goes: the org page open now, in that org, or
 * its projects when the current page belongs to a project or to no section.
 *
 * @param entries - The registry's entries.
 * @param pathname - The URL path open now.
 * @param org - The org id to switch to.
 * @returns The path.
 */
export function orgSwitchPath(entries: ConsoleNavEntries, pathname: string, org: string): string {
  const current = currentEntry(entries.org, pathname);
  return current === undefined ? orgPath(org) : generatePath(current.pattern, { org });
}

/**
 * Where switching to another project goes: the section open now, in that
 * project, or its flags when the current page belongs to no project section.
 *
 * @param entries - The registry's entries.
 * @param pathname - The URL path open now.
 * @param org - The org id.
 * @param project - The project key to switch to.
 * @returns The path.
 */
export function projectSwitchPath(
  entries: ConsoleNavEntries,
  pathname: string,
  org: string,
  project: string,
): string {
  const current = currentEntry(entries.project, pathname);
  return current === undefined
    ? projectPath(org, project)
    : generatePath(current.pattern, { org, project });
}

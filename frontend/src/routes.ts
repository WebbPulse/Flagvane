/**
 * The console's URL scheme and the hook reading its parameters.
 */

import { useParams } from 'react-router-dom';

/** The sign-in page's path. */
export const SIGN_IN_PATH = '/login';

/**
 * The path of an org's project picker.
 *
 * @param org - The org id.
 * @returns The path.
 */
export function orgPath(org: string): string {
  return `/orgs/${encodeURIComponent(org)}`;
}

/**
 * The path of a project's flag list.
 *
 * @param org - The org id.
 * @param project - The project key.
 * @returns The path.
 */
export function projectPath(org: string, project: string): string {
  return `${orgPath(org)}/projects/${encodeURIComponent(project)}`;
}

/**
 * The path of the form creating a flag in a project.
 *
 * @param org - The org id.
 * @param project - The project key.
 * @returns The path.
 */
export function newFlagPath(org: string, project: string): string {
  return `${projectPath(org, project)}/flags/new`;
}

/**
 * The path of a flag's edit page.
 *
 * @param org - The org id.
 * @param project - The project key.
 * @param flag - The flag key.
 * @returns The path.
 */
export function flagPath(org: string, project: string, flag: string): string {
  return `${projectPath(org, project)}/flags/${encodeURIComponent(flag)}`;
}

/** A route parameter the console's paths carry. */
export type RouteParam = 'org' | 'project' | 'flag';

/**
 * Reads a route parameter that the matched route always defines.
 *
 * @param name - The parameter to read.
 * @returns Its value.
 * @throws Error When the matched route lacks it, a routing mistake.
 */
export function useRouteParam(name: RouteParam): string {
  const value = useParams()[name];
  if (value === undefined) {
    throw new Error(`The route has no :${name} parameter.`);
  }
  return value;
}

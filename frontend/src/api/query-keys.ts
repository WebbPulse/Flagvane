/**
 * The keys the console's polled queries and paged lists read under, shared with the writes
 * that invalidate them.
 */

import type { QueryKey } from '@webbpulse/api-client';

/** The query keys, one builder per resource. */
export const queryKeys = {
  /**
   * The signed-in user's orgs.
   *
   * @returns The key.
   */
  myOrgs: (): QueryKey => ['my-orgs'],
  /**
   * An org's members.
   *
   * @param org - The org id.
   * @returns The key.
   */
  members: (org: string): QueryKey => ['members', org],
  /**
   * An org's pending invites.
   *
   * @param org - The org id.
   * @returns The key.
   */
  invites: (org: string): QueryKey => ['invites', org],
  /**
   * An org's projects.
   *
   * @param org - The org id.
   * @returns The key.
   */
  projects: (org: string): QueryKey => ['projects', org],
  /**
   * Every project of an org, read to find the archived ones.
   *
   * @param org - The org id.
   * @returns The key.
   */
  archivedProjects: (org: string): QueryKey => ['archived-projects', org],
  /**
   * One project.
   *
   * @param org - The org id.
   * @param project - The project key.
   * @returns The key.
   */
  project: (org: string, project: string): QueryKey => ['project', org, project],
  /**
   * A project's environments, the flag list's columns.
   *
   * @param org - The org id.
   * @param project - The project key.
   * @returns The key.
   */
  environments: (org: string, project: string): QueryKey => ['environments', org, project],
  /**
   * A project's environments, as the environments page lists them.
   *
   * @param org - The org id.
   * @param project - The project key.
   * @param includeArchived - Whether archived environments are listed too.
   * @returns The key.
   */
  environmentList: (org: string, project: string, includeArchived: boolean): QueryKey => [
    'environment-list',
    org,
    project,
    includeArchived,
  ],
  /**
   * A project's flags, the flag list's rows.
   *
   * @param org - The org id.
   * @param project - The project key.
   * @returns The key.
   */
  flags: (org: string, project: string): QueryKey => ['flags', org, project],
  /**
   * A project's archived flags.
   *
   * @param org - The org id.
   * @param project - The project key.
   * @returns The key.
   */
  archivedFlags: (org: string, project: string): QueryKey => ['archived-flags', org, project],
  /**
   * One flag.
   *
   * @param org - The org id.
   * @param project - The project key.
   * @param flag - The flag key.
   * @returns The key.
   */
  flag: (org: string, project: string, flag: string): QueryKey => ['flag', org, project, flag],
  /**
   * A flag's configuration in one environment.
   *
   * @param org - The org id.
   * @param project - The project key.
   * @param flag - The flag key.
   * @param environment - The environment key.
   * @returns The key.
   */
  flagEnvironment: (org: string, project: string, flag: string, environment: string): QueryKey => [
    'flag-environment',
    org,
    project,
    flag,
    environment,
  ],
  /**
   * An environment's SDK keys, as listed: ids, names and prefixes, never a
   * minted secret.
   *
   * @param org - The org id.
   * @param project - The project key.
   * @param environment - The environment key.
   * @returns The key.
   */
  sdkKeys: (org: string, project: string, environment: string): QueryKey => [
    'sdk-keys',
    org,
    project,
    environment,
  ],
};

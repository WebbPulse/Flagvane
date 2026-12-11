/**
 * The keys the console's polled queries read under, shared with the writes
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
   * An org's projects.
   *
   * @param org - The org id.
   * @returns The key.
   */
  projects: (org: string): QueryKey => ['projects', org],
  /**
   * A project's flags and environments, read together by the flag list.
   *
   * @param org - The org id.
   * @param project - The project key.
   * @returns The key.
   */
  flags: (org: string, project: string): QueryKey => ['flags', org, project],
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
   * An org's billing summary.
   *
   * @param org - The org id.
   * @returns The key.
   */
  billing: (org: string): QueryKey => ['billing', org],
};

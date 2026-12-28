/**
 * What every change to an environment refreshes.
 */

import type { QueryKey } from '@webbpulse/api-client/react';

import { queryKeys } from '../../api/query-keys';

/**
 * Lists the reads a change to a project's environments makes stale: both forms
 * of this page's list, and the flag list's columns.
 *
 * @param org - The org id.
 * @param project - The project key.
 * @returns The query keys.
 */
export function environmentReads(org: string, project: string): QueryKey[] {
  return [
    queryKeys.environments(org, project),
    queryKeys.environmentList(org, project, false),
    queryKeys.environmentList(org, project, true),
  ];
}

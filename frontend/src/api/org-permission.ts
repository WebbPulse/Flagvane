/**
 * What the signed-in user may do in an org, for hiding controls the API would
 * refuse. The API still decides every request.
 */

import { usePolledQuery } from '@webbpulse/api-client/react';
import { canInOrg, MY_ORGS_PATH, parseOrgSummaries, type OrgPermission } from '@webbpulse/tenancy';

import { useFlagvaneApi } from './context';
import { queryKeys } from './query-keys';

/**
 * Whether the signed-in user's role grants a permission in an org.
 *
 * @param org - The org id.
 * @param permission - The permission.
 * @returns Whether the role grants it, or undefined until the role is known.
 */
export function useOrgPermission(org: string, permission: OrgPermission): boolean | undefined {
  const api = useFlagvaneApi();
  const orgs = usePolledQuery(
    async ({ signal }) => (await api.http.get(MY_ORGS_PATH, { signal })).data,
    { queryKey: queryKeys.myOrgs(), parse: parseOrgSummaries },
  );
  const summary = orgs.data?.find(({ orgId }) => orgId === org);
  return summary === undefined ? undefined : canInOrg(summary, permission);
}

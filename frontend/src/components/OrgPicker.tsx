/**
 * The landing page: choose one of the signed-in user's orgs.
 */

import { errorMessage } from '@webbpulse/api-client';
import { usePolledQuery } from '@webbpulse/api-client/react';
import { Link } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { queryKeys } from '../api/query-keys';
import { orgPath } from '../routes';
import { ErrorList } from './ErrorList';

/**
 * Renders the user's orgs as links to their projects.
 *
 * @returns The page.
 */
export function OrgPicker() {
  const api = useFlagvaneApi();
  const orgs = usePolledQuery(({ signal }) => api.listMyOrgs({ signal }), {
    queryKey: queryKeys.myOrgs(),
  });

  return (
    <section>
      <h2>Choose an organization</h2>
      <ErrorList
        messages={
          orgs.error === null
            ? []
            : [errorMessage(orgs.error, 'Your organizations could not be loaded.')]
        }
      />
      {orgs.isLoading ? <p>Loading organizations…</p> : null}
      {orgs.data?.length === 0 ? <p>You are not a member of any organization yet.</p> : null}
      <ul>
        {orgs.data?.map((org) => (
          <li key={org.orgId}>
            <Link to={orgPath(org.orgId)}>{org.name}</Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

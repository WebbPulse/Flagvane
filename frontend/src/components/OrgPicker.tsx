/**
 * The landing page: choose one of the signed-in user's orgs, or create one.
 */

import { errorMessage } from '@webbpulse/api-client';
import { usePolledQuery } from '@webbpulse/api-client/react';
import { Spinner } from '@webbpulse/ui';
import { Link } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { queryKeys } from '../api/query-keys';
import { orgPath } from '../routes';
import { ErrorList } from './ErrorList';
import { OrgCreateForm } from './OrgCreateForm';

/**
 * Renders the user's orgs as links to their projects, and the form creating
 * another. A user in no org is asked to create their first one.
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
      {orgs.isLoading ? <Spinner label="Loading organizations" /> : null}
      {orgs.data?.length === 0 ? (
        <p>You are not a member of any organization yet. Create one to get started.</p>
      ) : null}
      <ul>
        {orgs.data?.map((org) => (
          <li key={org.orgId}>
            <Link to={orgPath(org.orgId)}>{org.name}</Link>
          </li>
        ))}
      </ul>
      {orgs.data === null ? null : <OrgCreateForm />}
    </section>
  );
}

/**
 * The guard around every org-scoped page: the route's org id must be a
 * well-formed ULID before anything is requested for it.
 */

import { isOrgId } from '@webbpulse/tenancy';
import { Outlet } from 'react-router-dom';

import { useRouteParam } from '../routes';

/**
 * Renders the nested org page for a well-formed org id, and a not found
 * message for anything else.
 *
 * @returns The nested page or the message.
 */
export function OrgRoute() {
  const org = useRouteParam('org');
  if (!isOrgId(org)) {
    return <p>Organization not found.</p>;
  }
  return <Outlet />;
}

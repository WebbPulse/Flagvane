/**
 * Lists an org's projects so one can be opened.
 */

import { errorMessage } from '@webbpulse/api-client';
import { usePolledQuery } from '@webbpulse/api-client/react';
import { Spinner } from '@webbpulse/ui';
import { Link } from 'react-router-dom';
import { z } from 'zod';

import { useFlagvaneApi } from '../api/context';
import { listAll } from '../api/flagvane';
import { queryKeys } from '../api/query-keys';
import { projectSchema } from '../api/schemas';
import { billingPath, projectPath, useRouteParam } from '../routes';
import { ErrorList } from './ErrorList';

/**
 * Renders the org's live projects as links to their flag lists, and a link to
 * the org's billing.
 *
 * @returns The page.
 */
export function ProjectPicker() {
  const api = useFlagvaneApi();
  const org = useRouteParam('org');
  const projects = usePolledQuery(
    ({ signal }) =>
      listAll((cursor) =>
        api.listProjects(org, cursor === undefined ? { signal } : { cursor, signal }),
      ),
    { queryKey: queryKeys.projects(org), parse: z.array(projectSchema) },
  );

  return (
    <section>
      <h2>Projects</h2>
      <p>
        <Link to={billingPath(org)}>Billing</Link>
      </p>
      <ErrorList
        messages={
          projects.error === null
            ? []
            : [errorMessage(projects.error, 'The projects could not be loaded.')]
        }
      />
      {projects.isLoading ? <Spinner label="Loading projects" /> : null}
      {projects.data?.length === 0 ? <p>This organization has no projects yet.</p> : null}
      <ul>
        {projects.data?.map((project) => (
          <li key={project.key}>
            <Link to={projectPath(org, project.key)}>{project.name}</Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

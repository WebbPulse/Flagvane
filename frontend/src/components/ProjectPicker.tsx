/**
 * Lists an org's projects so one can be opened.
 */

import { errorMessage } from '@webbpulse/api-client';
import { DEFAULT_POLL_INTERVAL_MS, usePagedList } from '@webbpulse/api-client/react';
import { Button, EmptyState, Spinner } from '@webbpulse/ui';
import { Link } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { pageFetcher } from '../api/flagvane';
import { queryKeys } from '../api/query-keys';
import type { Project } from '../api/schemas';
import { billingPath, projectPath, useRouteParam } from '../routes';
import { SignalFlag } from './Brand';
import { ErrorList } from './ErrorList';

/**
 * Renders the org's live projects as links to their flag lists, a page at a
 * time with page one kept fresh, and a link to the org's billing.
 *
 * @returns The page.
 */
export function ProjectPicker() {
  const api = useFlagvaneApi();
  const org = useRouteParam('org');
  const projects = usePagedList<Project>({
    queryKey: queryKeys.projects(org),
    fetchPage: pageFetcher((options) => api.listProjects(org, options)),
    refetchInterval: DEFAULT_POLL_INTERVAL_MS,
    getKey: (project) => project.key,
  });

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
      {projects.items?.length === 0 ? (
        <EmptyState
          icon={<SignalFlag rollout={0} />}
          message="This organization has no projects yet."
        />
      ) : null}
      <ul>
        {projects.items?.map((project) => (
          <li key={project.key}>
            <Link to={projectPath(org, project.key)}>{project.name}</Link>
          </li>
        ))}
      </ul>
      {projects.hasMore ? (
        <Button type="button" loading={projects.isFetchingNext} onClick={projects.fetchNext}>
          Load more projects
        </Button>
      ) : null}
    </section>
  );
}

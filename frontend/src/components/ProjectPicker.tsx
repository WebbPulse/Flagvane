/**
 * An org's projects: the live ones to open, the archived ones to restore, and
 * the dialog creating a new one.
 */

import {
  Count,
  DEFAULT_POLL_INTERVAL_MS,
  useInfiniteList,
  type InfiniteListResult,
} from '@webbpulse/api-client/react';
import { EmptyState, SkeletonRows, Tabs } from '@webbpulse/ui';
import { Link } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { infinitePageFetcher } from '../api/flagvane';
import { useOrgPermission } from '../api/org-permission';
import { queryKeys } from '../api/query-keys';
import type { Project } from '../api/schemas';
import { projectPath, useRouteParam } from '../routes';
import { ArchivedProjects } from './ArchivedProjects';
import { RaisedFlag } from './Brand';
import { ListEnd } from './ListEnd';
import { PageHeader } from './PageHeader';
import { ProjectCreateDialog } from './ProjectCreateDialog';

/** Props of {@link LiveProjects}. */
interface LiveProjectsProps {
  /** The org id. */
  org: string;
  /** Whether the user may create projects. */
  canCreate: boolean;
  /** The org's live projects. */
  projects: Omit<InfiniteListResult<Project>, 'sentinelRef'>;
  /** The list's sentinel ref, which reads the next page once in view. */
  sentinelRef: InfiniteListResult<Project>['sentinelRef'];
}

/**
 * Renders the org's live projects as links to their flag lists, reading
 * further pages as the end of the list comes into view. With none yet, it says
 * what a project is and offers to create the first one.
 *
 * @param props - The org, its live projects and whether the user may create
 *   more.
 * @returns The list.
 */
function LiveProjects({ org, canCreate, projects, sentinelRef }: LiveProjectsProps) {
  return (
    <div className="fv-project-view">
      {projects.isLoading ? <SkeletonRows label="Loading projects" /> : null}
      {projects.items?.length === 0 && !projects.hasMore ? (
        <EmptyState
          size="lg"
          icon={<RaisedFlag />}
          title="This organization has no projects yet."
          message="A project holds a set of feature flags and the environments they run in."
          action={
            canCreate ? (
              <ProjectCreateDialog org={org} triggerLabel="Create your first project" />
            ) : undefined
          }
        />
      ) : null}
      {projects.items === null || projects.items.length === 0 ? null : (
        <>
          <p className="fv-meta">
            Projects: <Count {...projects} />
          </p>
          <ul className="fv-project-list" aria-label="Active projects">
            {projects.items.map((project) => (
              <li key={project.key}>
                <Link to={projectPath(org, project.key)}>{project.name}</Link>
              </li>
            ))}
          </ul>
        </>
      )}
      <ListEnd
        list={projects}
        sentinelRef={sentinelRef}
        loadingLabel="Loading more projects"
        errorFallback="The projects could not be loaded."
      />
    </div>
  );
}

/**
 * Renders the org's projects under an active and an archived tab, with a
 * button creating one for members who may write. Page one of the live projects
 * is kept fresh.
 *
 * While the org has no live projects the header leaves creating to the empty
 * state, on both tabs, even when it has archived ones. The header's button
 * also waits for the first load, so it does not show and then vanish.
 *
 * @returns The page.
 */
export function ProjectPicker() {
  const org = useRouteParam('org');
  const canWrite = useOrgPermission(org, 'data:write');
  const api = useFlagvaneApi();
  const { sentinelRef, ...projects } = useInfiniteList({
    queryKey: queryKeys.projects(org),
    fetchPage: infinitePageFetcher((options) => api.listProjects(org, options)),
    refetchInterval: DEFAULT_POLL_INTERVAL_MS,
    getKey: (project: Project) => project.key,
  });
  const offersCreate = canWrite === true && !projects.isLoading && projects.items?.length !== 0;

  return (
    <section>
      <PageHeader
        title="Projects"
        actions={offersCreate ? <ProjectCreateDialog org={org} /> : undefined}
      />
      <Tabs
        label="Projects by state"
        tabs={[
          {
            value: 'active',
            label: 'Active',
            content: (
              <LiveProjects
                org={org}
                canCreate={canWrite === true}
                projects={projects}
                sentinelRef={sentinelRef}
              />
            ),
          },
          {
            value: 'archived',
            label: 'Archived',
            content: <ArchivedProjects org={org} canRestore={canWrite === true} />,
          },
        ]}
      />
    </section>
  );
}

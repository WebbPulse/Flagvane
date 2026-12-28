/**
 * An org's archived projects, each with a button restoring it.
 */

import { errorMessage } from '@webbpulse/api-client';
import { useInfiniteList, useMutationWithRefetch } from '@webbpulse/api-client/react';
import { Button, SkeletonRows } from '@webbpulse/ui';
import { useRef, useState } from 'react';

import { useFlagvaneApi } from '../api/context';
import { infinitePageFetcher } from '../api/flagvane';
import { queryKeys } from '../api/query-keys';
import type { Project } from '../api/schemas';
import { BillingLapsedNotice } from './BillingLapsedNotice';
import { ErrorList } from './ErrorList';
import { ListEnd } from './ListEnd';

/** Props of {@link ArchivedProjects}. */
export interface ArchivedProjectsProps {
  /** The org id. */
  org: string;
  /** Whether the signed-in user may restore projects. */
  canRestore: boolean;
}

/**
 * Renders the archived projects. The API lists them mixed in with the live
 * ones, so a page may add none: reading goes on while the end of the list is in
 * view, no count is shown, and their absence is said only after the last page.
 *
 * @param props - The org and whether restoring is allowed.
 * @returns The list.
 */
export function ArchivedProjects({ org, canRestore }: ArchivedProjectsProps) {
  const api = useFlagvaneApi();
  const [notice, setNotice] = useState('');
  const noticeRef = useRef<HTMLParagraphElement>(null);
  const { sentinelRef, ...projects } = useInfiniteList({
    queryKey: queryKeys.archivedProjects(org),
    fetchPage: infinitePageFetcher((options) =>
      api.listProjects(org, { ...options, includeArchived: true }),
    ),
  });
  const restore = useMutationWithRefetch(
    (project: Project) => api.restoreProject(org, project.key, project.version),
    [queryKeys.projects(org), queryKeys.archivedProjects(org)],
  );
  const archived = projects.items?.filter((project) => project.archived);

  /**
   * Restores a project and says so, re-reading the list when it is refused.
   *
   * @param project - The project, as last read.
   */
  const restoreProject = (project: Project): void => {
    setNotice('');
    restore.mutate(project).then(
      () => {
        setNotice(`${project.name} was restored.`);
        noticeRef.current?.focus();
      },
      () => {
        projects.refetch();
      },
    );
  };

  return (
    <div className="fv-project-view">
      <p role="status" ref={noticeRef} tabIndex={-1}>
        {notice}
      </p>
      <ErrorList
        messages={
          restore.error === null
            ? []
            : [errorMessage(restore.error, 'The project could not be restored.')]
        }
      />
      <BillingLapsedNotice org={org} errors={[restore.error]} />
      {projects.isLoading ? <SkeletonRows label="Loading archived projects" /> : null}
      {archived?.length === 0 && !projects.hasMore ? (
        <p>This organization has no archived projects.</p>
      ) : null}
      {archived === undefined || archived.length === 0 ? null : (
        <ul className="fv-project-list" aria-label="Archived projects">
          {archived.map((project) => (
            <li key={project.key} className="fv-project-row">
              <span className="fv-flag-name">
                {project.name}
                <code className="fv-flag-key">{project.key}</code>
              </span>
              {canRestore ? (
                <Button
                  variant="outline"
                  size="sm"
                  aria-label={`Restore ${project.name}`}
                  disabled={restore.isMutating}
                  onClick={() => {
                    restoreProject(project);
                  }}
                >
                  Restore
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      <ListEnd
        list={projects}
        sentinelRef={sentinelRef}
        loadingLabel="Loading more archived projects"
        errorFallback="The archived projects could not be loaded."
      />
    </div>
  );
}

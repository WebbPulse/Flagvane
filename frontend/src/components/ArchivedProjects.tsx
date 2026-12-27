/**
 * An org's archived projects, each with a button restoring it.
 */

import { errorMessage } from '@webbpulse/api-client';
import { useAllPages, useMutationWithRefetch } from '@webbpulse/api-client/react';
import { Button, LoadError, SkeletonRows } from '@webbpulse/ui';
import { useRef, useState } from 'react';

import { useFlagvaneApi } from '../api/context';
import { pageFetcher } from '../api/flagvane';
import { queryKeys } from '../api/query-keys';
import type { Project } from '../api/schemas';
import { BillingLapsedNotice } from './BillingLapsedNotice';
import { ErrorList } from './ErrorList';

/** Props of {@link ArchivedProjects}. */
export interface ArchivedProjectsProps {
  /** The org id. */
  org: string;
  /** Whether the signed-in user may restore projects. */
  canRestore: boolean;
}

/**
 * Renders the archived projects. The API lists them mixed in with the live
 * ones, so every page is read before the list, or its absence, is shown.
 *
 * @param props - The org and whether restoring is allowed.
 * @returns The list.
 */
export function ArchivedProjects({ org, canRestore }: ArchivedProjectsProps) {
  const api = useFlagvaneApi();
  const [notice, setNotice] = useState('');
  const noticeRef = useRef<HTMLParagraphElement>(null);
  const projects = useAllPages<Project>({
    reason: 'completeness-critical',
    queryKey: queryKeys.archivedProjects(org),
    fetchPage: pageFetcher((options) =>
      api.listProjects(org, { ...options, includeArchived: true }),
    ),
    getKey: (project) => project.key,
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
      {projects.error === null ? null : (
        <LoadError
          message={errorMessage(projects.error, 'The archived projects could not be loaded.')}
          onRetry={projects.refetch}
        />
      )}
      {archived?.length === 0 ? <p>This organization has no archived projects.</p> : null}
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
    </div>
  );
}

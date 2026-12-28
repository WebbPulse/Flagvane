/**
 * A project's settings page: change its name and description, or archive it.
 */

import { errorMessage } from '@webbpulse/api-client';
import {
  setPolledQueryData,
  useMutationWithRefetch,
  usePolledQuery,
} from '@webbpulse/api-client/react';
import { Button, ConfirmDialog, LoadError, SkeletonRows, useToast } from '@webbpulse/ui';
import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';

import { useFlagvaneApi } from '../../api/context';
import { isVersionConflict } from '../../api/errors';
import { useOrgPermission } from '../../api/org-permission';
import { queryKeys } from '../../api/query-keys';
import { projectSchema, projectUpdateSchema, type Project } from '../../api/schemas';
import { BillingLapsedNotice } from '../../components/BillingLapsedNotice';
import { ErrorList } from '../../components/ErrorList';
import { apiFieldErrors, issueFieldErrors, type FieldErrors } from '../../components/field-errors';
import { PageHeader } from '../../components/PageHeader';
import {
  ProjectDescriptionField,
  ProjectNameField,
  type ProjectFieldValues,
} from '../../components/ProjectFields';
import { orgPath, useRouteParam } from '../../routes';

/** Props of {@link ProjectSettings}. */
interface ProjectSettingsProps {
  /** The org id. */
  org: string;
  /** The project as last read. */
  project: Project;
  /** Whether the user may change the project; undefined until their role is known. */
  canWrite: boolean | undefined;
}

/** Edits not saved yet, with the version they were started from. */
interface ProjectDraft extends ProjectFieldValues {
  /** The version the edits replace. */
  version: number;
}

/** The fields the form shows an error beside. */
const FORM_FIELDS = ['name', 'description'] as const;

/**
 * Renders a loaded project's settings.
 *
 * A draft keeps the version it was started from, so a change someone else
 * makes meanwhile is refused as a conflict instead of being overwritten.
 *
 * @param props - The project and whether it may be changed.
 * @returns The form and the danger zone.
 */
function ProjectSettings({ org, project, canWrite }: ProjectSettingsProps) {
  const api = useFlagvaneApi();
  const navigate = useNavigate();
  const toast = useToast();
  const [draft, setDraft] = useState<ProjectDraft | null>(null);
  const [problems, setProblems] = useState<FieldErrors>({});
  const projectKey = queryKeys.project(org, project.key);
  const lists = [queryKeys.projects(org), queryKeys.archivedProjects(org)];
  const save = useMutationWithRefetch(
    (changes: ProjectDraft) => api.updateProject(org, project.key, changes),
    lists,
  );
  const archive = useMutationWithRefetch(
    (version: number) => api.archiveProject(org, project.key, version),
    lists,
  );
  const reload = useMutationWithRefetch(() => api.getProject(org, project.key), lists);

  const values: ProjectDraft = draft ?? project;
  const readOnly = canWrite !== true || project.archived;
  const conflicted = isVersionConflict(save.error) || isVersionConflict(archive.error);

  /**
   * Applies one edit to the draft, starting it from the project when there is
   * none.
   *
   * @param change - The edited field.
   */
  const edit = (change: Partial<ProjectFieldValues>) => {
    setDraft({
      version: values.version,
      name: values.name,
      description: values.description,
      ...change,
    });
  };

  /**
   * Shows a project the API just answered with and drops the draft.
   *
   * @param latest - The project.
   */
  const adopt = (latest: Project) => {
    setPolledQueryData(projectKey, latest);
    setDraft(null);
    setProblems({});
  };

  /**
   * Validates the draft against the update schema and saves it.
   *
   * @param event - The form submission.
   */
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (draft === null) {
      toast.show('There are no changes to save.');
      return;
    }
    archive.reset();
    save.reset();
    const parsed = projectUpdateSchema.safeParse(draft);
    if (!parsed.success) {
      setProblems(issueFieldErrors(parsed.error.issues));
      return;
    }
    setProblems({});
    save.mutate(parsed.data).then(
      (saved) => {
        adopt(saved);
        toast.show('Project saved.');
      },
      () => undefined,
    );
  };

  /**
   * Archives the project and returns to the project list. A refusal closes the
   * confirmation and is shown on the page.
   */
  const archiveProject = async (): Promise<void> => {
    save.reset();
    try {
      setPolledQueryData(projectKey, await archive.mutate(values.version));
    } catch {
      return;
    }
    toast.show(`${project.name} was archived.`);
    await navigate(orgPath(org));
  };

  /** Replaces the draft with the project as it is now. */
  const reloadProject = () => {
    reload.mutate().then(
      (latest) => {
        save.reset();
        archive.reset();
        adopt(latest);
      },
      () => undefined,
    );
  };

  const errors = save.error === null ? problems : apiFieldErrors(save.error);
  const saveFailures =
    save.error === null || conflicted || FORM_FIELDS.some((field) => errors[field] !== undefined)
      ? []
      : [errorMessage(save.error, 'The project could not be saved.')];
  const archiveFailures =
    archive.error === null || conflicted
      ? []
      : [errorMessage(archive.error, 'The project could not be archived.')];
  const busy = save.isMutating || archive.isMutating || reload.isMutating;

  return (
    <>
      {project.archived ? (
        <p className="fv-meta">This project is archived. Restore it from the project list.</p>
      ) : null}
      {canWrite === false ? (
        <p className="fv-meta">Your role can view these settings but not change them.</p>
      ) : null}
      {conflicted ? (
        <div role="alert" className="fv-conflict">
          <p>
            Someone else changed this project, so nothing was saved. Reload it to see their changes.
            Any edits you have not saved are discarded.
          </p>
          {reload.error === null ? null : (
            <p>{errorMessage(reload.error, 'The project could not be reloaded.')}</p>
          )}
          <Button variant="outline" onClick={reloadProject} loading={reload.isMutating}>
            Reload project
          </Button>
        </div>
      ) : null}
      <form onSubmit={submit} noValidate aria-label="Project details">
        <ProjectNameField
          value={values.name}
          errors={errors}
          readOnly={readOnly}
          onChange={(name) => {
            edit({ name });
          }}
        />
        <ProjectDescriptionField
          value={values.description}
          errors={errors}
          readOnly={readOnly}
          onChange={(description) => {
            edit({ description });
          }}
        />
        <ErrorList messages={saveFailures} />
        <BillingLapsedNotice org={org} errors={[save.error]} />
        {readOnly ? null : (
          <div className="fv-form-actions">
            <Button type="submit" disabled={busy || conflicted} loading={save.isMutating}>
              Save changes
            </Button>
          </div>
        )}
      </form>
      {readOnly ? null : (
        <section className="fv-danger-zone" aria-labelledby="project-danger-zone">
          <h3 id="project-danger-zone">Danger zone</h3>
          <p>
            Archiving stops this project&apos;s flags being served: its SDK keys are refused until
            it is restored. Nothing is deleted.
          </p>
          <ErrorList messages={archiveFailures} />
          <BillingLapsedNotice org={org} errors={[archive.error]} />
          <ConfirmDialog
            title={`Archive ${project.name}?`}
            variant="destructive"
            confirmLabel="Archive"
            onConfirm={archiveProject}
            trigger={
              <Button variant="destructive-outline" disabled={busy || conflicted}>
                Archive project
              </Button>
            }
          >
            Apps using its SDK keys stop getting flag updates straight away. You can restore the
            project from the Archived tab.
          </ConfirmDialog>
        </section>
      )}
    </>
  );
}

/**
 * Loads the project named by the route and renders its settings.
 *
 * @returns The page.
 */
export function ProjectSettingsPage() {
  const api = useFlagvaneApi();
  const org = useRouteParam('org');
  const key = useRouteParam('project');
  const canWrite = useOrgPermission(org, 'data:write');
  const project = usePolledQuery(({ signal }) => api.getProject(org, key, { signal }), {
    queryKey: queryKeys.project(org, key),
    parse: projectSchema,
  });

  return (
    <section>
      <PageHeader
        title="Project settings"
        description={
          <>
            Key <code>{key}</code>
          </>
        }
      />
      {project.isLoading ? <SkeletonRows count={3} label="Loading project" /> : null}
      {project.error !== null && project.data === null ? (
        <LoadError
          message={errorMessage(project.error, 'The project could not be loaded.')}
          onRetry={() => {
            void project.refetch();
          }}
        />
      ) : null}
      {project.data === null ? null : (
        <ProjectSettings key={key} org={org} project={project.data} canWrite={canWrite} />
      )}
    </section>
  );
}

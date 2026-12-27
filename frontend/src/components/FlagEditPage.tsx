/**
 * A flag's edit page: change its details or archive it.
 */

import { errorMessage } from '@webbpulse/api-client';
import { useMutationWithRefetch, usePolledQuery } from '@webbpulse/api-client/react';
import { Button, Spinner } from '@webbpulse/ui';
import { useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { queryKeys } from '../api/query-keys';
import { flagSchema, flagUpdateSchema, type Flag, type FlagUpdate } from '../api/schemas';
import { projectPath, useRouteParam } from '../routes';
import { BillingLapsedNotice } from './BillingLapsedNotice';
import { ErrorList } from './ErrorList';
import { flagFieldValues, issueMessages, parseTags, type FlagFieldValues } from './flag-fields';
import { formatFlagKind } from './flag-kind';
import { FlagFields } from './FlagFields';
import { PageHeader } from './PageHeader';

/** Props of {@link FlagEditForm}. */
interface FlagEditFormProps {
  /** The org id. */
  org: string;
  /** The project key. */
  project: string;
  /** The flag as last read. */
  flag: Flag;
}

/**
 * Renders the edit form of a loaded flag, with its archive action.
 *
 * @param props - The flag and where it lives.
 * @returns The form.
 */
function FlagEditForm({ org, project, flag }: FlagEditFormProps) {
  const api = useFlagvaneApi();
  const navigate = useNavigate();
  const [fields, setFields] = useState<FlagFieldValues>(() => flagFieldValues(flag));
  const [problems, setProblems] = useState<string[]>([]);
  const keys = [queryKeys.flags(org, project), queryKeys.flag(org, project, flag.key)];
  const save = useMutationWithRefetch(
    (body: FlagUpdate) => api.updateFlag(org, project, flag.key, body),
    keys,
  );
  const archive = useMutationWithRefetch(
    () => api.archiveFlag(org, project, flag.key, flag.version),
    keys,
  );

  /** Returns to the project's flag list. */
  const backToList = () => {
    void navigate(projectPath(org, project));
  };

  /**
   * Validates the form against the update schema and saves the changes.
   *
   * @param event - The form submission.
   */
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const parsed = flagUpdateSchema.safeParse({
      version: flag.version,
      name: fields.name,
      description: fields.description,
      client_side: fields.clientSide,
      tags: parseTags(fields.tags),
    });
    if (!parsed.success) {
      setProblems(issueMessages(parsed.error.issues));
      return;
    }
    setProblems([]);
    save.mutate(parsed.data).then(backToList, () => undefined);
  };

  /** Archives the flag and returns to the flag list. */
  const archiveFlag = () => {
    archive.mutate().then(backToList, () => undefined);
  };

  const failures = [
    ...problems,
    ...(save.error === null ? [] : [errorMessage(save.error, 'The flag could not be saved.')]),
    ...(archive.error === null
      ? []
      : [errorMessage(archive.error, 'The flag could not be archived.')]),
  ];
  const busy = save.isMutating || archive.isMutating;

  return (
    <>
      <p className="fv-meta">
        Key <code>{flag.key}</code> · Kind {formatFlagKind(flag.kind)}
      </p>
      <form onSubmit={submit} noValidate>
        <FlagFields values={fields} onChange={setFields} />
        <ErrorList messages={failures} />
        <BillingLapsedNotice org={org} errors={[save.error, archive.error]} />
        <div className="fv-form-actions">
          <Button type="submit" disabled={busy} loading={save.isMutating}>
            Save changes
          </Button>
          <Button asChild variant="ghost">
            <Link to={projectPath(org, project)}>Cancel</Link>
          </Button>
        </div>
      </form>
      <section className="fv-danger-zone" aria-labelledby="flag-danger-zone">
        <h3 id="flag-danger-zone">Danger zone</h3>
        {flag.archived ? (
          <p>This flag is archived.</p>
        ) : (
          <>
            <p>Archive this flag once no code reads it any more.</p>
            <Button
              variant="destructive-outline"
              onClick={archiveFlag}
              disabled={busy}
              loading={archive.isMutating}
            >
              Archive flag
            </Button>
          </>
        )}
      </section>
    </>
  );
}

/**
 * Loads the flag named by the route and renders its edit form.
 *
 * @returns The page.
 */
export function FlagEditPage() {
  const api = useFlagvaneApi();
  const org = useRouteParam('org');
  const project = useRouteParam('project');
  const flagKey = useRouteParam('flag');
  const flag = usePolledQuery(({ signal }) => api.getFlag(org, project, flagKey, { signal }), {
    queryKey: queryKeys.flag(org, project, flagKey),
    parse: flagSchema,
  });

  return (
    <section>
      <PageHeader title="Edit flag" />
      <ErrorList
        messages={
          flag.error === null ? [] : [errorMessage(flag.error, 'The flag could not be loaded.')]
        }
      />
      {flag.isLoading ? <Spinner label="Loading flag" /> : null}
      {flag.data === null ? null : (
        <FlagEditForm key={flag.data.version} org={org} project={project} flag={flag.data} />
      )}
    </section>
  );
}

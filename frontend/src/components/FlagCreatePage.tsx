/**
 * The form creating a boolean flag in a project.
 */

import { errorMessage } from '@webbpulse/api-client';
import { useMutationWithRefetch } from '@webbpulse/api-client/react';
import { Button, Field, Input } from '@webbpulse/ui';
import { useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { forgetPagedList } from '../api/paged-cache';
import { queryKeys } from '../api/query-keys';
import { flagCreateSchema, type FlagCreate } from '../api/schemas';
import { projectPath, useRouteParam } from '../routes';
import { BillingLapsedNotice } from './BillingLapsedNotice';
import { ErrorList } from './ErrorList';
import { EMPTY_FLAG_FIELDS, issueMessages, parseTags, type FlagFieldValues } from './flag-fields';
import { FlagFields } from './FlagFields';

/** A boolean flag's variations: on serves `true`, off serves `false`. */
const BOOLEAN_VARIATIONS: FlagCreate['variations'] = [
  { value: true, name: 'On', description: '' },
  { value: false, name: 'Off', description: '' },
];

/**
 * Renders the create form and, on save, opens the project's flag list.
 *
 * @returns The page.
 */
export function FlagCreatePage() {
  const api = useFlagvaneApi();
  const navigate = useNavigate();
  const org = useRouteParam('org');
  const project = useRouteParam('project');
  const [key, setKey] = useState('');
  const [fields, setFields] = useState<FlagFieldValues>(EMPTY_FLAG_FIELDS);
  const [problems, setProblems] = useState<string[]>([]);
  const create = useMutationWithRefetch(
    (body: FlagCreate) => api.createFlag(org, project, body),
    queryKeys.flags(org, project),
  );

  /**
   * Validates the form against the create schema and saves the flag.
   *
   * @param event - The form submission.
   */
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const parsed = flagCreateSchema.safeParse({
      key: key.trim(),
      name: fields.name,
      description: fields.description,
      kind: 'boolean',
      variations: BOOLEAN_VARIATIONS,
      defaults: { on_variation: 0, off_variation: 1 },
      client_side: fields.clientSide,
      tags: parseTags(fields.tags),
    });
    if (!parsed.success) {
      setProblems(issueMessages(parsed.error.issues));
      return;
    }
    setProblems([]);
    create.mutate(parsed.data).then(
      () => {
        forgetPagedList(queryKeys.flags(org, project));
        void navigate(projectPath(org, project));
      },
      () => undefined,
    );
  };

  const failures =
    create.error === null
      ? problems
      : [errorMessage(create.error, 'The flag could not be created.')];

  return (
    <section>
      <h2>New flag</h2>
      <form onSubmit={submit} noValidate>
        <Field label="Key">
          {(control) => (
            <Input
              {...control}
              name="key"
              required
              value={key}
              onChange={(event) => {
                setKey(event.target.value);
              }}
            />
          )}
        </Field>
        <FlagFields values={fields} onChange={setFields} />
        <ErrorList messages={failures} />
        <BillingLapsedNotice org={org} errors={[create.error]} />
        <Button type="submit" loading={create.isMutating}>
          Create flag
        </Button>
        <Button asChild variant="ghost">
          <Link to={projectPath(org, project)}>Cancel</Link>
        </Button>
      </form>
    </section>
  );
}

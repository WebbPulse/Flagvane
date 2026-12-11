/**
 * The form creating an org, which the signed-in user then owns.
 */

import { errorMessage } from '@webbpulse/api-client';
import { useMutationWithRefetch } from '@webbpulse/api-client/react';
import { Button, Field, Input } from '@webbpulse/ui';
import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { queryKeys } from '../api/query-keys';
import { orgCreateSchema, type OrgCreate } from '../api/schemas';
import { orgPath } from '../routes';
import { ErrorList } from './ErrorList';
import { issueMessages } from './flag-fields';
import { slugFromName } from './org-slug';

/**
 * Renders the create form and, on save, opens the new org.
 *
 * The slug follows the name until the user edits it.
 *
 * @returns The form.
 */
export function OrgCreateForm() {
  const api = useFlagvaneApi();
  const navigate = useNavigate();
  const [name, setName] = useState('');
  const [slug, setSlug] = useState('');
  const [slugEdited, setSlugEdited] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);
  const create = useMutationWithRefetch(
    (body: OrgCreate) => api.createOrg(body),
    queryKeys.myOrgs(),
  );

  /**
   * Validates the form against the create schema and creates the org.
   *
   * @param event - The form submission.
   */
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const parsed = orgCreateSchema.safeParse({ name, slug: slug.trim() });
    if (!parsed.success) {
      setProblems(issueMessages(parsed.error.issues));
      return;
    }
    setProblems([]);
    create.mutate(parsed.data).then(
      (org) => navigate(orgPath(org.orgId)),
      () => undefined,
    );
  };

  const failures =
    create.error === null
      ? problems
      : [errorMessage(create.error, 'The organization could not be created.')];

  return (
    <form onSubmit={submit} noValidate aria-label="Create organization">
      <h3>Create organization</h3>
      <Field label="Name">
        {(control) => (
          <Input
            {...control}
            name="name"
            required
            value={name}
            onChange={(event) => {
              setName(event.target.value);
              if (!slugEdited) {
                setSlug(slugFromName(event.target.value));
              }
            }}
          />
        )}
      </Field>
      <Field label="Slug">
        {(control) => (
          <Input
            {...control}
            name="slug"
            required
            value={slug}
            onChange={(event) => {
              setSlug(event.target.value);
              setSlugEdited(true);
            }}
          />
        )}
      </Field>
      <ErrorList messages={failures} />
      <Button type="submit" loading={create.isMutating}>
        Create organization
      </Button>
    </form>
  );
}

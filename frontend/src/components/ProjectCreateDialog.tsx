/**
 * The button and dialog creating a project.
 */

import { errorMessage, getErrorCode } from '@webbpulse/api-client';
import { useMutationWithRefetch } from '@webbpulse/api-client/react';
import { Button, Dialog, Field, Input } from '@webbpulse/ui';
import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { ALREADY_EXISTS_ERROR_CODE } from '../api/errors';
import { queryKeys } from '../api/query-keys';
import { resourceCreateSchema, type ResourceCreate } from '../api/schemas';
import { projectPath } from '../routes';
import { BillingLapsedNotice } from './BillingLapsedNotice';
import { ErrorList } from './ErrorList';
import { apiFieldErrors, issueFieldErrors, type FieldErrors } from './field-errors';
import { slugFromName } from './org-slug';
import {
  ProjectDescriptionField,
  ProjectNameField,
  type ProjectFieldValues,
} from './ProjectFields';

/** Props of {@link ProjectCreateForm}. */
interface ProjectCreateFormProps {
  /** The org id. */
  org: string;
}

/** Props of {@link ProjectCreateDialog}. */
export interface ProjectCreateDialogProps extends ProjectCreateFormProps {
  /** The words on the button opening the dialog; defaults to "New project". */
  triggerLabel?: string;
}

/** The fields the form shows an error beside. */
const FORM_FIELDS = ['key', 'name', 'description'] as const;

/**
 * Reads the field errors off a refused create, placing a duplicate key beside
 * the key.
 *
 * @param error - The create's error, or `null` when it did not fail.
 * @returns The messages by field.
 */
function createFieldErrors(error: unknown): FieldErrors {
  return getErrorCode(error) === ALREADY_EXISTS_ERROR_CODE
    ? { key: 'A project with this key already exists. It may be archived.' }
    : apiFieldErrors(error);
}

/**
 * Renders the create form and, on save, opens the new project.
 *
 * The key follows the name until the user edits it.
 *
 * @param props - The org.
 * @returns The form.
 */
function ProjectCreateForm({ org }: ProjectCreateFormProps) {
  const api = useFlagvaneApi();
  const navigate = useNavigate();
  const [values, setValues] = useState<ProjectFieldValues>({ name: '', description: '' });
  const [key, setKey] = useState('');
  const [keyEdited, setKeyEdited] = useState(false);
  const [problems, setProblems] = useState<FieldErrors>({});
  const create = useMutationWithRefetch(
    (body: ResourceCreate) => api.createProject(org, body),
    [queryKeys.projects(org), queryKeys.archivedProjects(org)],
  );

  /**
   * Validates the form against the create schema and creates the project.
   *
   * @param event - The form submission.
   */
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    create.reset();
    const parsed = resourceCreateSchema.safeParse({ ...values, key: key.trim() });
    if (!parsed.success) {
      setProblems(issueFieldErrors(parsed.error.issues));
      return;
    }
    setProblems({});
    create.mutate(parsed.data).then(
      (project) => navigate(projectPath(org, project.key)),
      () => undefined,
    );
  };

  const errors = create.error === null ? problems : createFieldErrors(create.error);
  const unplaced =
    create.error === null || FORM_FIELDS.some((field) => errors[field] !== undefined)
      ? []
      : [errorMessage(create.error, 'The project could not be created.')];

  return (
    <form onSubmit={submit} noValidate aria-label="Create project" className="fv-dialog-form">
      <ProjectNameField
        value={values.name}
        errors={errors}
        onChange={(name) => {
          setValues({ ...values, name });
          if (!keyEdited) {
            setKey(slugFromName(name));
          }
        }}
      />
      <Field
        label="Key"
        required
        hint="Used by the API and SDKs. It cannot be changed later."
        error={errors['key']}
      >
        {(control) => (
          <Input
            {...control}
            name="key"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            value={key}
            onChange={(event) => {
              setKey(event.target.value);
              setKeyEdited(true);
            }}
          />
        )}
      </Field>
      <ProjectDescriptionField
        value={values.description}
        errors={errors}
        onChange={(description) => {
          setValues({ ...values, description });
        }}
      />
      <ErrorList messages={unplaced} />
      <BillingLapsedNotice org={org} errors={[create.error]} />
      <div className="fv-form-actions">
        <Button type="submit" loading={create.isMutating}>
          Create project
        </Button>
      </div>
    </form>
  );
}

/**
 * Renders a button which opens the create form in a dialog. Each opening
 * starts from an empty form.
 *
 * @param props - The org and the button's words.
 * @returns The button and its dialog.
 */
export function ProjectCreateDialog({
  org,
  triggerLabel = 'New project',
}: ProjectCreateDialogProps) {
  return (
    <Dialog
      title="New project"
      description="A project holds its own flags and environments."
      trigger={<Button>{triggerLabel}</Button>}
    >
      <ProjectCreateForm org={org} />
    </Dialog>
  );
}

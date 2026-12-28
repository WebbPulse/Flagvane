/**
 * The button and dialog creating an environment.
 */

import { errorMessage, getErrorCode } from '@webbpulse/api-client';
import { useMutationWithRefetch } from '@webbpulse/api-client/react';
import { Button, Dialog, Field, Input, useToast } from '@webbpulse/ui';
import { useState, type FormEvent } from 'react';

import { useFlagvaneApi } from '../../api/context';
import { ALREADY_EXISTS_ERROR_CODE } from '../../api/errors';
import { resourceCreateSchema, type ResourceCreate } from '../../api/schemas';
import { BillingLapsedNotice } from '../../components/BillingLapsedNotice';
import { ErrorList } from '../../components/ErrorList';
import { apiFieldErrors, issueFieldErrors, type FieldErrors } from '../../components/field-errors';
import { slugFromName } from '../../components/org-slug';
import {
  ProjectDescriptionField,
  ProjectNameField,
  type ProjectFieldValues,
} from '../../components/ProjectFields';
import { environmentReads } from './environment-writes';

/** Props of {@link EnvironmentCreateDialog}. */
export interface EnvironmentCreateDialogProps {
  /** The org id. */
  org: string;
  /** The project key. */
  project: string;
}

/** Props of {@link EnvironmentCreateForm}. */
interface EnvironmentCreateFormProps extends EnvironmentCreateDialogProps {
  /** Called once the environment exists. */
  onCreated: () => void;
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
    ? { key: 'An environment with this key already exists. It may be archived.' }
    : apiFieldErrors(error);
}

/**
 * Renders the create form. The key follows the name until the user edits it.
 *
 * @param props - The project and what to do once the environment exists.
 * @returns The form.
 */
function EnvironmentCreateForm({ org, project, onCreated }: EnvironmentCreateFormProps) {
  const api = useFlagvaneApi();
  const toast = useToast();
  const [values, setValues] = useState<ProjectFieldValues>({ name: '', description: '' });
  const [key, setKey] = useState('');
  const [keyEdited, setKeyEdited] = useState(false);
  const [problems, setProblems] = useState<FieldErrors>({});
  const create = useMutationWithRefetch(
    (body: ResourceCreate) => api.createEnvironment(org, project, body),
    environmentReads(org, project),
  );

  /**
   * Validates the form against the create schema and creates the environment.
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
      (created) => {
        toast.show(`${created.name} was created.`);
        onCreated();
      },
      () => undefined,
    );
  };

  const errors = create.error === null ? problems : createFieldErrors(create.error);
  const unplaced =
    create.error === null || FORM_FIELDS.some((field) => errors[field] !== undefined)
      ? []
      : [errorMessage(create.error, 'The environment could not be created.')];

  return (
    <form onSubmit={submit} noValidate aria-label="Create environment" className="fv-dialog-form">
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
          Create environment
        </Button>
      </div>
    </form>
  );
}

/**
 * Renders a button which opens the create form in a dialog. Each opening
 * starts from an empty form.
 *
 * @param props - The org and project.
 * @returns The button and its dialog.
 */
export function EnvironmentCreateDialog({ org, project }: EnvironmentCreateDialogProps) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog
      title="New environment"
      description="Every flag starts off in a new environment, with its own targeting and SDK keys."
      open={open}
      onOpenChange={setOpen}
      trigger={<Button>New environment</Button>}
    >
      <EnvironmentCreateForm
        org={org}
        project={project}
        onCreated={() => {
          setOpen(false);
        }}
      />
    </Dialog>
  );
}

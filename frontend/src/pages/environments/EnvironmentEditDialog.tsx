/**
 * The button and dialog changing an environment's name and description.
 */

import { errorMessage } from '@webbpulse/api-client';
import { invalidateQueries, useMutationWithRefetch } from '@webbpulse/api-client/react';
import { Button, Dialog, useToast } from '@webbpulse/ui';
import { useState, type FormEvent } from 'react';

import { useFlagvaneApi } from '../../api/context';
import { isVersionConflict } from '../../api/errors';
import { projectUpdateSchema, type Environment, type ResourceUpdate } from '../../api/schemas';
import { BillingLapsedNotice } from '../../components/BillingLapsedNotice';
import { ErrorList } from '../../components/ErrorList';
import { apiFieldErrors, issueFieldErrors, type FieldErrors } from '../../components/field-errors';
import {
  ProjectDescriptionField,
  ProjectNameField,
  type ProjectFieldValues,
} from '../../components/ProjectFields';
import { environmentReads } from './environment-writes';

/** Props of {@link EnvironmentEditDialog}. */
export interface EnvironmentEditDialogProps {
  /** The org id. */
  org: string;
  /** The environment as last read. */
  environment: Environment;
}

/** Props of {@link EnvironmentEditForm}. */
interface EnvironmentEditFormProps extends EnvironmentEditDialogProps {
  /** Called when the form is finished with. */
  onDone: () => void;
}

/** The fields the form shows an error beside. */
const FORM_FIELDS = ['name', 'description'] as const;

/**
 * Renders the edit form.
 *
 * It keeps the version it was opened with, so a change someone else makes
 * meanwhile is refused as a conflict instead of being overwritten.
 *
 * @param props - The environment and what to do when finished.
 * @returns The form.
 */
function EnvironmentEditForm({ org, environment, onDone }: EnvironmentEditFormProps) {
  const api = useFlagvaneApi();
  const toast = useToast();
  const [version] = useState(environment.version);
  const [values, setValues] = useState<ProjectFieldValues>({
    name: environment.name,
    description: environment.description,
  });
  const [problems, setProblems] = useState<FieldErrors>({});
  const reads = environmentReads(org, environment.project_key);
  const save = useMutationWithRefetch(
    (body: ResourceUpdate) =>
      api.updateEnvironment(org, environment.project_key, environment.key, body),
    reads,
  );
  const conflicted = isVersionConflict(save.error);

  /**
   * Validates the form against the update schema and saves it.
   *
   * @param event - The form submission.
   */
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    save.reset();
    const parsed = projectUpdateSchema.safeParse({ ...values, version });
    if (!parsed.success) {
      setProblems(issueFieldErrors(parsed.error.issues));
      return;
    }
    setProblems({});
    save.mutate(parsed.data).then(
      (saved) => {
        toast.show(`${saved.name} was saved.`);
        onDone();
      },
      () => undefined,
    );
  };

  /** Drops the edits and reads the environments as they are now. */
  const reload = () => {
    for (const key of reads) {
      invalidateQueries(key);
    }
    onDone();
  };

  const errors = save.error === null ? problems : apiFieldErrors(save.error);
  const unplaced =
    save.error === null || conflicted || FORM_FIELDS.some((field) => errors[field] !== undefined)
      ? []
      : [errorMessage(save.error, 'The environment could not be saved.')];

  return (
    <form onSubmit={submit} noValidate aria-label="Edit environment" className="fv-dialog-form">
      {conflicted ? (
        <div role="alert" className="fv-conflict">
          <p>
            Someone else changed this environment, so nothing was saved. Reload to see their
            changes. Your edits here are discarded.
          </p>
          <Button variant="outline" onClick={reload}>
            Reload environments
          </Button>
        </div>
      ) : null}
      <ProjectNameField
        value={values.name}
        errors={errors}
        onChange={(name) => {
          setValues({ ...values, name });
        }}
      />
      <ProjectDescriptionField
        value={values.description}
        errors={errors}
        onChange={(description) => {
          setValues({ ...values, description });
        }}
      />
      <ErrorList messages={unplaced} />
      <BillingLapsedNotice org={org} errors={[save.error]} />
      <div className="fv-form-actions">
        <Button type="submit" disabled={conflicted} loading={save.isMutating}>
          Save changes
        </Button>
      </div>
    </form>
  );
}

/**
 * Renders a button which opens the edit form in a dialog.
 *
 * @param props - The org and environment.
 * @returns The button and its dialog.
 */
export function EnvironmentEditDialog({ org, environment }: EnvironmentEditDialogProps) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog
      title={`Edit ${environment.name}`}
      description={
        <>
          Key <code>{environment.key}</code>. It cannot be changed.
        </>
      }
      open={open}
      onOpenChange={setOpen}
      trigger={
        <Button variant="outline" size="sm" aria-label={`Edit ${environment.name}`}>
          Edit
        </Button>
      }
    >
      <EnvironmentEditForm
        org={org}
        environment={environment}
        onDone={() => {
          setOpen(false);
        }}
      />
    </Dialog>
  );
}

/**
 * The name and description inputs of a project form.
 */

import { Field, Input, Textarea } from '@webbpulse/ui';

import type { FieldErrors } from './field-errors';

/** The raw values of the shared project fields, as the form holds them. */
export interface ProjectFieldValues {
  /** The project's name. */
  name: string;
  /** The project's description. */
  description: string;
}

/** Props of {@link ProjectNameField} and {@link ProjectDescriptionField}. */
export interface ProjectFieldProps {
  /** The current value. */
  value: string;
  /** Called with the next value on every edit. */
  onChange: (value: string) => void;
  /** The form's field errors. */
  errors: FieldErrors;
}

/**
 * Renders a project's name input.
 *
 * @param props - The value, the change handler and the form's errors.
 * @returns The input.
 */
export function ProjectNameField({ value, onChange, errors }: ProjectFieldProps) {
  return (
    <Field label="Name" required error={errors['name']}>
      {(control) => (
        <Input
          {...control}
          name="name"
          maxLength={200}
          value={value}
          onChange={(event) => {
            onChange(event.target.value);
          }}
        />
      )}
    </Field>
  );
}

/**
 * Renders a project's description input.
 *
 * @param props - The value, the change handler and the form's errors.
 * @returns The input.
 */
export function ProjectDescriptionField({ value, onChange, errors }: ProjectFieldProps) {
  return (
    <Field label="Description" error={errors['description']}>
      {(control) => (
        <Textarea
          {...control}
          name="description"
          maxLength={2000}
          value={value}
          onChange={(event) => {
            onChange(event.target.value);
          }}
        />
      )}
    </Field>
  );
}

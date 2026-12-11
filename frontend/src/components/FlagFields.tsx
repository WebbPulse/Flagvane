/**
 * The name, description, tags and client-side inputs of a flag form.
 */

import { Checkbox, Field, Input, Textarea } from '@webbpulse/ui';
import { useId } from 'react';

import type { FlagFieldValues } from './flag-fields';

/** Props of {@link FlagFields}. */
export interface FlagFieldsProps {
  /** The current values. */
  values: FlagFieldValues;
  /** Called with the next values on every edit. */
  onChange: (values: FlagFieldValues) => void;
}

/**
 * Renders the shared flag inputs as controlled fields.
 *
 * @param props - The values and the change handler.
 * @returns The inputs.
 */
export function FlagFields({ values, onChange }: FlagFieldsProps) {
  const clientSideId = useId();
  return (
    <>
      <Field label="Name">
        {(control) => (
          <Input
            {...control}
            name="name"
            required
            maxLength={200}
            value={values.name}
            onChange={(event) => {
              onChange({ ...values, name: event.target.value });
            }}
          />
        )}
      </Field>
      <Field label="Description">
        {(control) => (
          <Textarea
            {...control}
            name="description"
            maxLength={2000}
            value={values.description}
            onChange={(event) => {
              onChange({ ...values, description: event.target.value });
            }}
          />
        )}
      </Field>
      <Field label="Tags">
        {(control) => (
          <Input
            {...control}
            name="tags"
            value={values.tags}
            onChange={(event) => {
              onChange({ ...values, tags: event.target.value });
            }}
          />
        )}
      </Field>
      <div>
        <Checkbox
          id={clientSideId}
          name="clientSide"
          checked={values.clientSide}
          onCheckedChange={(checked) => {
            onChange({ ...values, clientSide: checked === true });
          }}
        />
        <label htmlFor={clientSideId}>Available to client-side SDKs</label>
      </div>
    </>
  );
}

/**
 * The name, description, tags and client-side inputs of a flag form.
 */

import { Checkbox, Field, Input, Textarea } from '@webbpulse/ui';
import { useId, type ReactNode } from 'react';

import type { FlagFieldValues } from './flag-fields';

/** Props of {@link FlagFields}. */
export interface FlagFieldsProps {
  /** The current values. */
  values: FlagFieldValues;
  /** Called with the next values on every edit. */
  onChange: (values: FlagFieldValues) => void;
  /** Inputs that come first in the details section, such as the key on create. */
  leading?: ReactNode;
}

/**
 * Renders the shared flag inputs as controlled fields, grouped into a details
 * section and an SDK access section.
 *
 * @param props - The values, the change handler and any leading inputs.
 * @returns The inputs.
 */
export function FlagFields({ values, onChange, leading }: FlagFieldsProps) {
  const clientSideId = useId();
  return (
    <>
      <fieldset className="fv-form-section">
        <legend>Details</legend>
        {leading}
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
      </fieldset>
      <fieldset className="fv-form-section">
        <legend>SDK access</legend>
        <div className="fv-checkbox-row">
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
      </fieldset>
    </>
  );
}

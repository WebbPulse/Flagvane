/**
 * The name, description, tags and client-side inputs of a flag form.
 */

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
  return (
    <>
      <label>
        Name
        <input
          name="name"
          required
          maxLength={200}
          value={values.name}
          onChange={(event) => {
            onChange({ ...values, name: event.target.value });
          }}
        />
      </label>
      <label>
        Description
        <textarea
          name="description"
          maxLength={2000}
          value={values.description}
          onChange={(event) => {
            onChange({ ...values, description: event.target.value });
          }}
        />
      </label>
      <label>
        Tags
        <input
          name="tags"
          value={values.tags}
          onChange={(event) => {
            onChange({ ...values, tags: event.target.value });
          }}
        />
      </label>
      <label>
        <input
          type="checkbox"
          name="clientSide"
          checked={values.clientSide}
          onChange={(event) => {
            onChange({ ...values, clientSide: event.target.checked });
          }}
        />
        Available to client-side SDKs
      </label>
    </>
  );
}

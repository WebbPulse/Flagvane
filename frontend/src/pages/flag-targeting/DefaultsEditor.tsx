/**
 * The variations a flag serves when it is off and when nothing else matches.
 */

import { Field, Select } from '@webbpulse/ui';

import type { Targeting } from '../../api/schemas';
import type { FieldErrors } from '../../components/field-errors';
import { errorAt } from './targeting-draft';

/** The off choice serving the default written in the calling code. */
const CODE_DEFAULT = 'code-default';

/** The fallthrough choice keeping a percentage rollout. */
const ROLLOUT = 'rollout';

/** Props of {@link DefaultsEditor}. */
export interface DefaultsEditorProps {
  /** The targeting being edited. */
  targeting: Targeting;
  /** The saved fallthrough, whose rollout stays available to choose again. */
  savedFallthrough: Targeting['fallthrough'];
  /** Each variation's label, by index. */
  variations: readonly string[];
  /** The messages by field path. */
  errors: FieldErrors;
  /** Whether the user may not change anything. */
  readOnly: boolean;
  /** Receives the changed defaults. */
  onChange: (change: Partial<Pick<Targeting, 'off_variation' | 'fallthrough'>>) => void;
}

/**
 * Renders the off and fallthrough choices. A percentage rollout can be kept or
 * replaced with one variation, but not edited here.
 *
 * @param props - The targeting, its errors and what receives changes.
 * @returns The section.
 */
export function DefaultsEditor({
  targeting,
  savedFallthrough,
  variations,
  errors,
  readOnly,
  onChange,
}: DefaultsEditorProps) {
  const options = variations.map((label, index) => ({ value: String(index), label }));
  const { off_variation: off, fallthrough } = targeting;

  return (
    <fieldset className="fv-form-section">
      <legend>Defaults</legend>
      <Field
        label="When no target or rule matches"
        hint="Served to everyone else while the flag is on."
        error={errorAt(errors, 'targeting.fallthrough')}
      >
        {(control) => (
          <Select
            {...control}
            disabled={readOnly}
            value={fallthrough.rollout === null ? String(fallthrough.variation) : ROLLOUT}
            options={[
              ...options,
              ...(savedFallthrough.rollout === null
                ? []
                : [{ value: ROLLOUT, label: 'Percentage rollout, as saved' }]),
            ]}
            onValueChange={(value) => {
              onChange({
                fallthrough:
                  value === ROLLOUT
                    ? savedFallthrough
                    : { variation: Number(value), rollout: null },
              });
            }}
          />
        )}
      </Field>
      <Field
        label="When the flag is off"
        hint="Served to everyone while the flag is off."
        error={errorAt(errors, 'targeting.off_variation')}
      >
        {(control) => (
          <Select
            {...control}
            disabled={readOnly}
            value={off === null ? CODE_DEFAULT : String(off)}
            options={[{ value: CODE_DEFAULT, label: 'The default in your code' }, ...options]}
            onValueChange={(value) => {
              onChange({ off_variation: value === CODE_DEFAULT ? null : Number(value) });
            }}
          />
        )}
      </Field>
    </fieldset>
  );
}

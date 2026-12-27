/**
 * The individual targets of a flag: context keys served a chosen variation.
 */

import { Button, Field, Select, Textarea } from '@webbpulse/ui';
import { useRef } from 'react';

import { ErrorList } from '../../components/ErrorList';
import type { FieldErrors } from '../../components/field-errors';
import { errorAt, targetKind, type Target } from './targeting-draft';

/** Props of {@link TargetsEditor}. */
export interface TargetsEditorProps {
  /** The targets being edited. */
  targets: readonly Target[];
  /** Each variation's label, by index. */
  variations: readonly string[];
  /** The messages by field path. */
  errors: FieldErrors;
  /** Whether the user may not change anything. */
  readOnly: boolean;
  /** Receives the targets after an edit that keeps their positions. */
  onChange: (targets: Target[]) => void;
  /** Receives the targets after one is removed, which moves those after it. */
  onRemove: (targets: Target[]) => void;
}

/**
 * Renders one group of fields per target, with a button adding another.
 * Removing a target moves focus to that button, since the one pressed is gone.
 *
 * @param props - The targets, their errors and what receives changes.
 * @returns The section.
 */
export function TargetsEditor({
  targets,
  variations,
  errors,
  readOnly,
  onChange,
  onRemove,
}: TargetsEditorProps) {
  const addButton = useRef<HTMLButtonElement>(null);
  const options = variations.map((label, index) => ({ value: String(index), label }));
  const listError = errors['targeting.targets'];

  /**
   * Applies an edit to one target.
   *
   * @param position - The target's position.
   * @param change - The edited fields.
   */
  const edit = (position: number, change: Partial<Target>) => {
    onChange(
      targets.map((target, index) => (index === position ? { ...target, ...change } : target)),
    );
  };

  return (
    <fieldset className="fv-form-section">
      <legend>Individual targets</legend>
      <p className="fv-meta">
        While the flag is on, these context keys get the variation you choose, before any rule.
      </p>
      {targets.length === 0 ? <p>No context keys are targeted.</p> : null}
      {targets.map((target, position) => {
        const name = `Target ${String(position + 1)}`;
        const path = `targeting.targets.${String(position)}`;
        const keysError =
          errorAt(errors, `${path}.values`) ??
          errorAt(errors, `${path}.context_kind`) ??
          errors[path];
        return (
          <div key={position} role="group" aria-label={name} className="fv-target">
            <div className="fv-target-header">
              <span>{name}</span>
              {readOnly ? null : (
                <Button
                  type="button"
                  variant="ghost"
                  aria-label={`Remove target ${String(position + 1)}`}
                  onClick={() => {
                    onRemove(targets.filter((_, index) => index !== position));
                    addButton.current?.focus();
                  }}
                >
                  Remove
                </Button>
              )}
            </div>
            <Field label="Variation" error={errorAt(errors, `${path}.variation`)}>
              {(control) => (
                <Select
                  {...control}
                  disabled={readOnly}
                  value={String(target.variation)}
                  options={options}
                  onValueChange={(value) => {
                    edit(position, { variation: Number(value) });
                  }}
                />
              )}
            </Field>
            <Field
              label="Context keys"
              hint={
                target.context_kind === null
                  ? 'One key per line.'
                  : `One key per line, of context kind ${targetKind(target)}.`
              }
              error={keysError}
            >
              {(control) => (
                <Textarea
                  {...control}
                  multiline
                  rows={3}
                  readOnly={readOnly}
                  spellCheck={false}
                  autoCapitalize="none"
                  value={target.values.join('\n')}
                  onChange={(event) => {
                    const text = event.target.value;
                    edit(position, { values: text === '' ? [] : text.split('\n') });
                  }}
                />
              )}
            </Field>
          </div>
        );
      })}
      <ErrorList messages={listError === undefined ? [] : [listError]} />
      {readOnly ? null : (
        <div>
          <Button
            ref={addButton}
            type="button"
            variant="outline"
            onClick={() => {
              onChange([...targets, { values: [], variation: 0, context_kind: null }]);
            }}
          >
            Add target
          </Button>
        </div>
      )}
    </fieldset>
  );
}

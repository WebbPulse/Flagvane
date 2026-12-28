/**
 * The on/off switch of one flag in one environment.
 */

import { errorMessage } from '@webbpulse/api-client';
import { useMutationWithRefetch, usePolledQuery } from '@webbpulse/api-client/react';
import { ConfirmDialog, Switch } from '@webbpulse/ui';
import { useState } from 'react';

import { useFlagvaneApi } from '../api/context';
import { queryKeys } from '../api/query-keys';
import { flagEnvironmentSchema, type Flag, type FlagEnvironment } from '../api/schemas';
import { BillingLapsedNotice } from './BillingLapsedNotice';
import { SignalFlag } from './Brand';
import { flagState, formatFlagState, type FlagState } from './flag-state';

/** How often a switch re-reads its configuration, in milliseconds. */
const TOGGLE_POLL_MS = 60_000;

/** Props of {@link FlagToggle}. */
export interface FlagToggleProps {
  /** The org id. */
  org: string;
  /** The project key. */
  project: string;
  /** The flag. */
  flag: Flag;
  /** The environment key. */
  environment: string;
  /** The environment's name, for the switch's label. */
  environmentName: string;
  /** Whether the environment is production, so a change is marked and confirmed first. */
  production?: boolean;
}

/** Props of {@link StateChange}. */
interface StateChangeProps {
  /** The state the flag is in. */
  before: FlagState;
  /** The state the change leaves it in. */
  after: FlagState;
}

/**
 * Shows a flag's state before and after a change, each drawn and in words.
 *
 * @param props - The two states.
 * @returns The two states, side by side.
 */
function StateChange({ before, after }: StateChangeProps) {
  return (
    <dl className="fv-state-change">
      {[
        { term: 'Now', state: before },
        { term: 'After', state: after },
      ].map(({ term, state }) => (
        <div key={term}>
          <dt>{term}</dt>
          <dd>
            <SignalFlag rollout={state.rollout} on={state.on} />
            {formatFlagState(state)}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * Renders a switch showing whether the flag is on in the environment, which
 * turns it on or off while keeping the environment's targeting unchanged. In
 * production the change waits until a dialog, which names the project and draws
 * the state before and after, is accepted. A
 * signal flag and a label repeat the state, so it never rests on colour alone;
 * both are hidden from assistive technology, which reads on or off from the
 * switch itself and a partial rollout's share from the switch's name.
 *
 * @param props - The flag and the environment.
 * @returns The switch and any error from the last change.
 */
export function FlagToggle({
  org,
  project,
  flag,
  environment,
  environmentName,
  production = false,
}: FlagToggleProps) {
  const api = useFlagvaneApi();
  const { key: flagKey, name: flagName } = flag;
  const key = queryKeys.flagEnvironment(org, project, flagKey, environment);
  const config = usePolledQuery(
    ({ signal }) => api.getFlagEnvironment(org, project, flagKey, environment, { signal }),
    {
      queryKey: key,
      intervalMs: TOGGLE_POLL_MS,
      parse: flagEnvironmentSchema,
    },
  );
  const change = useMutationWithRefetch(
    (current: FlagEnvironment, on: boolean) =>
      api.putFlagEnvironment(org, project, flagKey, environment, {
        version: current.version,
        on,
        targeting: current.targeting,
      }),
    key,
  );
  const [pending, setPending] = useState<boolean | null>(null);
  const failure = change.error ?? config.error;
  const state = config.data === null ? null : flagState(flag, config.data);
  const partial = state !== null && state.on && state.rollout < 100;
  const label = `${flagName} in ${environmentName}`;
  const apply = (on: boolean) => {
    if (config.data !== null) {
      change.mutate(config.data, on).catch(() => undefined);
    }
  };

  return (
    <>
      <span className="fv-switch">
        <Switch
          aria-label={partial ? `${label}, on for ${formatFlagState(state)}` : label}
          checked={config.data?.on ?? false}
          disabled={config.data === null || change.isMutating}
          onCheckedChange={(on) => {
            if (production) {
              setPending(on);
            } else {
              apply(on);
            }
          }}
        />
        <span className="fv-switch-state" aria-hidden="true">
          {state === null ? null : (
            <>
              <SignalFlag rollout={state.rollout} on={state.on} />
              {formatFlagState(state)}
            </>
          )}
        </span>
      </span>
      {production ? (
        <ConfirmDialog
          open={pending !== null}
          onOpenChange={(open) => {
            if (!open) {
              setPending(null);
            }
          }}
          title={`Turn ${pending === false ? 'off' : 'on'} ${flagName} in ${environmentName}?`}
          variant={pending === false ? 'destructive' : 'default'}
          className="fv-confirm--production"
          confirmLabel={pending === false ? 'Turn off' : 'Turn on'}
          onConfirm={() => {
            if (pending !== null) {
              apply(pending);
            }
            setPending(null);
          }}
        >
          <p>
            This changes what live users of {environmentName} in project <code>{project}</code> see
            straight away.
          </p>
          {config.data === null || state === null ? null : (
            <StateChange
              before={state}
              after={flagState(flag, { ...config.data, on: pending ?? !config.data.on })}
            />
          )}
        </ConfirmDialog>
      ) : null}
      {failure === null ? null : (
        <span role="alert">
          {errorMessage(failure, `${flagName} could not be changed in ${environmentName}.`)}
        </span>
      )}
      <BillingLapsedNotice org={org} errors={[change.error]} />
    </>
  );
}

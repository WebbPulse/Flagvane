/**
 * The on/off switch of one flag in one environment.
 */

import { errorMessage } from '@webbpulse/api-client';
import { useMutationWithRefetch, usePolledQuery } from '@webbpulse/api-client/react';
import { ConfirmDialog, Switch } from '@webbpulse/ui';
import { useState } from 'react';

import { useFlagvaneApi } from '../api/context';
import { queryKeys } from '../api/query-keys';
import { flagEnvironmentSchema, type FlagEnvironment } from '../api/schemas';
import { BillingLapsedNotice } from './BillingLapsedNotice';

/** How often a switch re-reads its configuration, in milliseconds. */
const TOGGLE_POLL_MS = 60_000;

/** Props of {@link FlagToggle}. */
export interface FlagToggleProps {
  /** The org id. */
  org: string;
  /** The project key. */
  project: string;
  /** The flag key. */
  flag: string;
  /** The flag's name, for the switch's label. */
  flagName: string;
  /** The environment key. */
  environment: string;
  /** The environment's name, for the switch's label. */
  environmentName: string;
  /** Whether the environment is production, so a change is marked and confirmed first. */
  production?: boolean;
}

/**
 * Renders a switch showing whether the flag is on in the environment, which
 * turns it on or off while keeping the environment's targeting unchanged. In
 * production the change waits until a confirmation dialog is accepted. A
 * visible On or Off label repeats the state so it never rests on colour alone.
 *
 * @param props - The flag and the environment.
 * @returns The switch and any error from the last change.
 */
export function FlagToggle({
  org,
  project,
  flag,
  flagName,
  environment,
  environmentName,
  production = false,
}: FlagToggleProps) {
  const api = useFlagvaneApi();
  const key = queryKeys.flagEnvironment(org, project, flag, environment);
  const config = usePolledQuery(
    ({ signal }) => api.getFlagEnvironment(org, project, flag, environment, { signal }),
    {
      queryKey: key,
      intervalMs: TOGGLE_POLL_MS,
      parse: flagEnvironmentSchema,
    },
  );
  const change = useMutationWithRefetch(
    (current: FlagEnvironment, on: boolean) =>
      api.putFlagEnvironment(org, project, flag, environment, {
        version: current.version,
        on,
        targeting: current.targeting,
      }),
    key,
  );
  const [pending, setPending] = useState<boolean | null>(null);
  const failure = change.error ?? config.error;
  const apply = (on: boolean) => {
    if (config.data !== null) {
      change.mutate(config.data, on).catch(() => undefined);
    }
  };

  return (
    <>
      <span className="fv-switch">
        <Switch
          aria-label={`${flagName} in ${environmentName}`}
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
          {config.data?.on === true ? 'On' : 'Off'}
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
          confirmLabel={pending === false ? 'Turn off' : 'Turn on'}
          onConfirm={() => {
            if (pending !== null) {
              apply(pending);
            }
            setPending(null);
          }}
        >
          This changes what live users of {environmentName} see straight away.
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

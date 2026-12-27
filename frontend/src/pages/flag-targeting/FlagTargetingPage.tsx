/**
 * How a flag serves in one environment: on or off, its individual targets and
 * its default variations, edited as one draft and saved together.
 */

import { errorMessage } from '@webbpulse/api-client';
import {
  DEFAULT_POLL_INTERVAL_MS,
  setPolledQueryData,
  useMutationWithRefetch,
  usePagedList,
  usePolledQuery,
} from '@webbpulse/api-client/react';
import {
  Button,
  ConfirmDialog,
  Field,
  InlineField,
  LoadError,
  Select,
  SkeletonRows,
  Switch,
  useToast,
} from '@webbpulse/ui';
import { useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { useFlagvaneApi } from '../../api/context';
import { isVersionConflict } from '../../api/errors';
import { pageFetcher } from '../../api/flagvane';
import { useOrgPermission } from '../../api/org-permission';
import { queryKeys } from '../../api/query-keys';
import {
  flagEnvironmentSchema,
  flagSchema,
  type Environment,
  type Flag,
  type FlagEnvironment,
  type FlagEnvironmentUpdate,
  type Targeting,
} from '../../api/schemas';
import { BillingLapsedNotice } from '../../components/BillingLapsedNotice';
import { isProductionEnvironment } from '../../components/environments';
import { ErrorList } from '../../components/ErrorList';
import { apiFieldErrors, type FieldErrors } from '../../components/field-errors';
import { PageHeader } from '../../components/PageHeader';
import { flagPath, flagTargetingPath, useRouteParam } from '../../routes';
import { DefaultsEditor } from './DefaultsEditor';
import {
  draftUpdate,
  isChanged,
  startDraft,
  targetingProblems,
  unplacedErrors,
  variationLabel,
  type TargetingDraft,
} from './targeting-draft';
import { TargetsEditor } from './TargetsEditor';
import { useUnsavedGuard } from './unsaved-guard';

/** Props of {@link TargetingForm}. */
interface TargetingFormProps {
  /** The org id. */
  org: string;
  /** The flag. */
  flag: Flag;
  /** Its configuration in the environment, as last read. */
  config: FlagEnvironment;
  /** The environment's name. */
  environmentName: string;
  /** Whether saving changes what live users see, so it is confirmed first. */
  production: boolean;
  /** Whether the user may change the flag; undefined until their role is known. */
  canWrite: boolean | undefined;
}

/**
 * Words the rules and prerequisites this page keeps but does not edit.
 *
 * @param targeting - The targeting.
 * @returns The sentence, or `null` when there are none.
 */
function keptParts({ rules, prerequisites }: Targeting): string | null {
  const parts = [
    { count: rules.length, one: 'rule', many: 'rules' },
    { count: prerequisites.length, one: 'prerequisite', many: 'prerequisites' },
  ]
    .filter(({ count }) => count > 0)
    .map(({ count, one, many }) => `${String(count)} ${count === 1 ? one : many}`);
  return parts.length === 0
    ? null
    : `This flag also has ${parts.join(' and ')} here. Saving this page does not change that.`;
}

/**
 * Renders a loaded configuration's form.
 *
 * A draft keeps the configuration it was started from, so a change someone
 * else makes meanwhile is refused as a conflict instead of being overwritten.
 *
 * @param props - The flag, its configuration and whether it may be changed.
 * @returns The form and its dialogs.
 */
function TargetingForm({
  org,
  flag,
  config,
  environmentName,
  production,
  canWrite,
}: TargetingFormProps) {
  const api = useFlagvaneApi();
  const toast = useToast();
  const [draft, setDraft] = useState<TargetingDraft | null>(null);
  const [problems, setProblems] = useState<FieldErrors>({});
  const [confirming, setConfirming] = useState<FlagEnvironmentUpdate | null>(null);
  const { project_key: project, environment_key: environment } = config;
  const configKey = queryKeys.flagEnvironment(org, project, flag.key, environment);
  const save = useMutationWithRefetch(
    (body: FlagEnvironmentUpdate) =>
      api.putFlagEnvironment(org, project, flag.key, environment, body),
    configKey,
  );
  const reload = useMutationWithRefetch(
    () => api.getFlagEnvironment(org, project, flag.key, environment),
    configKey,
  );

  const values = draft ?? startDraft(config);
  const unsaved = draft !== null && isChanged(draft);
  const guard = useUnsavedGuard(unsaved);
  const readOnly = canWrite !== true || flag.archived;
  const conflicted = isVersionConflict(save.error);
  const busy = save.isMutating || reload.isMutating;
  const variations = flag.variations.map(variationLabel);
  const kept = keptParts(values.targeting);

  /**
   * Applies one edit to the draft, starting it when there is none.
   *
   * @param change - The edited part.
   */
  const edit = (change: Partial<Pick<TargetingDraft, 'on' | 'targeting'>>) => {
    setDraft({ ...values, ...change });
  };

  /**
   * Applies one edit to the draft's targeting.
   *
   * @param change - The edited part of the targeting.
   */
  const editTargeting = (change: Partial<Targeting>) => {
    edit({ targeting: { ...values.targeting, ...change } });
  };

  /** Drops the draft and everything said about it. */
  const discard = () => {
    setDraft(null);
    setProblems({});
    save.reset();
  };

  /**
   * Shows a configuration the API just answered with and drops the draft.
   *
   * @param latest - The configuration.
   */
  const adopt = (latest: FlagEnvironment) => {
    setPolledQueryData(configKey, latest);
    discard();
  };

  /**
   * Saves a checked draft. A refusal is shown on the page.
   *
   * @param body - The request's body.
   */
  const send = (body: FlagEnvironmentUpdate) => {
    save.mutate(body).then(
      (saved) => {
        adopt(saved);
        toast.show('Targeting saved.');
      },
      () => undefined,
    );
  };

  /**
   * Checks the draft, then saves it, or in production asks first.
   *
   * @param event - The form submission.
   */
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!unsaved) {
      toast.show('There are no changes to save.');
      return;
    }
    save.reset();
    const body = draftUpdate(values);
    setDraft({ ...values, targeting: body.targeting });
    const found = targetingProblems(body.targeting, flag.variations.length);
    setProblems(found);
    if (Object.keys(found).length > 0) {
      return;
    }
    if (production) {
      setConfirming(body);
    } else {
      send(body);
    }
  };

  /** Replaces the draft with the configuration as it is now. */
  const reloadConfig = () => {
    reload.mutate().then(adopt, () => undefined);
  };

  const refused = apiFieldErrors(save.error);
  const errors = save.error === null ? problems : refused;
  const failures =
    save.error !== null && !conflicted && Object.keys(refused).length === 0
      ? [errorMessage(save.error, 'The targeting could not be saved.')]
      : unplacedErrors(errors);

  return (
    <>
      {flag.archived ? <p className="fv-meta">This flag is archived.</p> : null}
      {canWrite === false ? (
        <p className="fv-meta">Your role can view this targeting but not change it.</p>
      ) : null}
      {conflicted ? (
        <div role="alert" className="fv-conflict">
          <p>
            Someone else changed this targeting, so nothing was saved. Reload it to see their
            changes. Any edits you have not saved are discarded.
          </p>
          {reload.error === null ? null : (
            <p>{errorMessage(reload.error, 'The targeting could not be reloaded.')}</p>
          )}
          <Button variant="outline" onClick={reloadConfig} loading={reload.isMutating}>
            Reload targeting
          </Button>
        </div>
      ) : null}
      <form onSubmit={submit} noValidate aria-label="Targeting">
        <fieldset className="fv-form-section">
          <legend>State</legend>
          <InlineField
            label={`On in ${environmentName}`}
            hint="While it is off, targets and rules are not used."
          >
            {(control) => (
              <Switch
                {...control}
                checked={values.on}
                disabled={readOnly || busy}
                onCheckedChange={(on) => {
                  edit({ on });
                }}
              />
            )}
          </InlineField>
        </fieldset>
        <TargetsEditor
          targets={values.targeting.targets}
          variations={variations}
          errors={errors}
          readOnly={readOnly || busy}
          onChange={(targets) => {
            editTargeting({ targets });
          }}
          onRemove={(targets) => {
            editTargeting({ targets });
            setProblems({});
            save.reset();
          }}
        />
        {kept === null ? null : <p className="fv-meta">{kept}</p>}
        <DefaultsEditor
          targeting={values.targeting}
          savedFallthrough={values.base.targeting.fallthrough}
          variations={variations}
          errors={errors}
          readOnly={readOnly || busy}
          onChange={editTargeting}
        />
        <ErrorList messages={failures} />
        <BillingLapsedNotice org={org} errors={[save.error]} />
        {readOnly ? null : (
          <div className="fv-form-actions">
            <Button type="submit" disabled={busy || conflicted} loading={save.isMutating}>
              Save changes
            </Button>
            {unsaved ? (
              <Button type="button" variant="ghost" disabled={busy} onClick={discard}>
                Discard
              </Button>
            ) : null}
            <span role="status" className="fv-meta">
              {unsaved ? 'Unsaved changes' : ''}
            </span>
          </div>
        )}
      </form>
      <ConfirmDialog
        open={confirming !== null}
        onOpenChange={(open) => {
          if (!open) {
            setConfirming(null);
          }
        }}
        title={`Save targeting in ${environmentName}?`}
        className="fv-confirm--production"
        confirmLabel="Save"
        onConfirm={() => {
          if (confirming !== null) {
            send(confirming);
          }
        }}
      >
        This changes what live users of {environmentName} in project <code>{project}</code> see
        straight away.
      </ConfirmDialog>
      <ConfirmDialog
        open={guard.asking}
        onOpenChange={(open) => {
          if (!open) {
            guard.stay();
          }
        }}
        title="Leave without saving?"
        variant="destructive"
        confirmLabel="Discard changes"
        cancelLabel="Keep editing"
        onConfirm={() => {
          discard();
          guard.leave();
        }}
      >
        Your changes to the targeting in {environmentName} have not been saved.
      </ConfirmDialog>
    </>
  );
}

/**
 * Loads the flag and environment named by the route, and renders the targeting
 * form with a switcher to the project's other environments.
 *
 * An environment that is not among those loaded so far is treated as
 * production, so a save is never sent unconfirmed by mistake.
 *
 * @returns The page.
 */
export function FlagTargetingPage() {
  const api = useFlagvaneApi();
  const navigate = useNavigate();
  const org = useRouteParam('org');
  const project = useRouteParam('project');
  const flagKey = useRouteParam('flag');
  const environmentKey = useRouteParam('environment');
  const canWrite = useOrgPermission(org, 'data:write');
  const environments = usePagedList<Environment>({
    queryKey: queryKeys.environments(org, project),
    fetchPage: pageFetcher((options) => api.listEnvironments(org, project, options)),
    refetchInterval: DEFAULT_POLL_INTERVAL_MS,
    getKey: (environment) => environment.key,
  });
  const flag = usePolledQuery(({ signal }) => api.getFlag(org, project, flagKey, { signal }), {
    queryKey: queryKeys.flag(org, project, flagKey),
    parse: flagSchema,
  });
  const config = usePolledQuery(
    ({ signal }) => api.getFlagEnvironment(org, project, flagKey, environmentKey, { signal }),
    {
      queryKey: queryKeys.flagEnvironment(org, project, flagKey, environmentKey),
      parse: flagEnvironmentSchema,
    },
  );

  const listed = environments.items ?? [];
  const environment = listed.find(({ key }) => key === environmentKey);
  const environmentName = environment?.name ?? environmentKey;
  const options = [
    ...(environment === undefined ? [{ value: environmentKey, label: environmentKey }] : []),
    ...listed.map(({ key, name }) => ({ value: key, label: name })),
  ];
  const loadError =
    (flag.data === null ? flag.error : null) ?? (config.data === null ? config.error : null);

  return (
    <section>
      <PageHeader
        title="Targeting"
        description={<Link to={flagPath(org, project, flagKey)}>{flag.data?.name ?? flagKey}</Link>}
        actions={
          <>
            <Field label="Environment">
              {(control) => (
                <Select
                  {...control}
                  value={environmentKey}
                  options={options}
                  onValueChange={(key) => {
                    void navigate(flagTargetingPath(org, project, flagKey, key));
                  }}
                />
              )}
            </Field>
            {environments.hasMore ? (
              <Button
                type="button"
                variant="outline"
                loading={environments.isFetchingNext}
                onClick={environments.fetchNext}
              >
                Load more environments
              </Button>
            ) : null}
          </>
        }
      />
      <ErrorList
        messages={
          environments.error === null
            ? []
            : [errorMessage(environments.error, 'The environments could not be loaded.')]
        }
      />
      {loadError === null ? null : (
        <LoadError
          message={errorMessage(loadError, 'The targeting could not be loaded.')}
          onRetry={() => {
            void flag.refetch();
            void config.refetch();
          }}
        />
      )}
      {loadError === null && (flag.data === null || config.data === null) ? (
        <SkeletonRows count={4} label="Loading targeting" />
      ) : null}
      {flag.data === null || config.data === null ? null : (
        <TargetingForm
          key={`${flagKey}/${environmentKey}`}
          org={org}
          flag={flag.data}
          config={config.data}
          environmentName={environmentName}
          production={environment === undefined || isProductionEnvironment(environment)}
          canWrite={canWrite}
        />
      )}
    </section>
  );
}

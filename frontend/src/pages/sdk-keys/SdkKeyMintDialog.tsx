/**
 * The button and dialog creating an SDK key and showing its secret once.
 */

import { errorMessage } from '@webbpulse/api-client';
import { useMutationWithRefetch, type MutationWithRefetch } from '@webbpulse/api-client/react';
import { Button, CopyButton, Dialog, Field, Select } from '@webbpulse/ui';
import { useState, type FormEvent } from 'react';

import { useFlagvaneApi } from '../../api/context';
import { queryKeys } from '../../api/query-keys';
import {
  sdkKeyCreateSchema,
  sdkKeyKindSchema,
  type Environment,
  type MintedSdkKey,
  type SdkKeyCreate,
  type SdkKeyKind,
} from '../../api/schemas';
import { BillingLapsedNotice } from '../../components/BillingLapsedNotice';
import { ErrorList } from '../../components/ErrorList';
import { apiFieldErrors, issueFieldErrors, type FieldErrors } from '../../components/field-errors';
import { ProjectNameField } from '../../components/ProjectFields';
import { KEY_KIND_HINTS, KEY_KIND_LABELS } from './key-kinds';

/** Props of {@link SdkKeyMintDialog}. */
export interface SdkKeyMintDialogProps {
  /** The org id. */
  org: string;
  /** The project key. */
  project: string;
  /** Whether the button is offered. A secret already showing stays either way. */
  offered: boolean;
  /** The environments a key can be created in. */
  environments: readonly Environment[];
  /** The key of the environment the form starts on. */
  environment: string;
  /** Called with the key of the environment a key was created in. */
  onCreated: (environment: string) => void;
}

/** Props of {@link SdkKeyMintForm}. */
interface SdkKeyMintFormProps extends Pick<SdkKeyMintDialogProps, 'org' | 'environments'> {
  /** The key of the chosen environment. */
  environment: string;
  /** Chooses another environment. */
  onEnvironmentChange: (environment: string) => void;
  /** The write creating the key. */
  mint: MutationWithRefetch<[SdkKeyCreate], MintedSdkKey>;
  /** Called with the new key and its secret. */
  onMinted: (minted: MintedSdkKey) => void;
}

/** The kinds as options, in the schema's order. */
const KIND_OPTIONS = sdkKeyKindSchema.options.map((kind) => ({
  value: kind,
  label: KEY_KIND_LABELS[kind],
}));

/**
 * Renders the form naming a key and choosing its environment and kind.
 *
 * @param props - The environments and the write.
 * @returns The form.
 */
function SdkKeyMintForm({
  org,
  environments,
  environment,
  onEnvironmentChange,
  mint,
  onMinted,
}: SdkKeyMintFormProps) {
  const [name, setName] = useState('');
  const [kind, setKind] = useState<SdkKeyKind>('server');
  const [problems, setProblems] = useState<FieldErrors>({});

  /**
   * Validates the form against the create schema and creates the key.
   *
   * @param event - The form submission.
   */
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    mint.reset();
    const parsed = sdkKeyCreateSchema.safeParse({ kind, name });
    if (!parsed.success) {
      setProblems(issueFieldErrors(parsed.error.issues));
      return;
    }
    setProblems({});
    mint.mutate(parsed.data).then(onMinted, () => undefined);
  };

  const errors = mint.error === null ? problems : apiFieldErrors(mint.error);
  const unplaced =
    mint.error === null || errors['name'] !== undefined
      ? []
      : [errorMessage(mint.error, 'The SDK key could not be created.')];

  return (
    <form onSubmit={submit} noValidate aria-label="Create SDK key" className="fv-dialog-form">
      <ProjectNameField value={name} errors={errors} onChange={setName} />
      <Field label="Environment" required>
        {(control) => (
          <Select
            {...control}
            value={environment}
            onValueChange={onEnvironmentChange}
            options={environments.map((option) => ({ value: option.key, label: option.name }))}
          />
        )}
      </Field>
      <Field label="Kind" required hint={KEY_KIND_HINTS[kind]}>
        {(control) => (
          <Select
            {...control}
            value={kind}
            options={KIND_OPTIONS}
            onValueChange={(value) => {
              setKind(sdkKeyKindSchema.parse(value));
            }}
          />
        )}
      </Field>
      <ErrorList messages={unplaced} />
      <BillingLapsedNotice org={org} errors={[mint.error]} />
      <div className="fv-form-actions">
        <Button type="submit" loading={mint.isMutating}>
          Create key
        </Button>
      </div>
    </form>
  );
}

/** Props of {@link SdkKeySecret}. */
interface SdkKeySecretProps {
  /** The key itself. */
  secret: string;
  /** Called when the user has kept the key. */
  onDone: () => void;
}

/**
 * Renders a new key's secret with a button copying it and one leaving it.
 *
 * @param props - The secret and what leaving it does.
 * @returns The secret.
 */
function SdkKeySecret({ secret, onDone }: SdkKeySecretProps) {
  return (
    <div className="fv-dialog-form">
      <p role="alert">
        Copy this key now. It will not be shown again, and it cannot be recovered. If you lose it,
        revoke it and create another.
      </p>
      <code className="fv-secret" data-testid="sdk-key-secret">
        {secret}
      </code>
      <div className="fv-form-actions">
        <CopyButton value={secret} label="Copy key" variant="primary" size="md" />
        <Button variant="outline" onClick={onDone}>
          Done
        </Button>
      </div>
    </div>
  );
}

/**
 * Renders a button which opens the create form in a dialog, then shows the new
 * key's secret there.
 *
 * The secret lives only in this component's state and is dropped as the dialog
 * closes. Only the Done button closes it while the secret shows, and nothing
 * closes it while the key is being created, so a stray click or Escape cannot
 * lose a key that can never be read again.
 *
 * @param props - The project, its environments and what a new key changes.
 * @returns The button and its dialog.
 */
export function SdkKeyMintDialog({
  org,
  project,
  offered,
  environments,
  environment,
  onCreated,
}: SdkKeyMintDialogProps) {
  const api = useFlagvaneApi();
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState(environment);
  const [minted, setMinted] = useState<MintedSdkKey | null>(null);
  const mint = useMutationWithRefetch(
    (body: SdkKeyCreate) => api.mintSdkKey(org, project, chosen, body),
    queryKeys.sdkKeys(org, project, chosen),
  );

  /**
   * Opens a fresh form on the page's environment, or closes the form.
   *
   * @param next - Whether the dialog should be open.
   */
  const changeOpen = (next: boolean) => {
    if (minted !== null || mint.isMutating) {
      return;
    }
    if (next) {
      setChosen(environment);
      mint.reset();
    }
    setOpen(next);
  };

  return (
    <Dialog
      title={minted === null ? 'New SDK key' : `${minted.sdk_key.name} was created`}
      description={
        minted === null ? 'An SDK key lets an app read the flags of one environment.' : undefined
      }
      hideClose={minted !== null}
      open={open}
      onOpenChange={changeOpen}
      trigger={offered ? <Button>New SDK key</Button> : undefined}
    >
      {minted === null ? (
        <SdkKeyMintForm
          org={org}
          environments={environments}
          environment={chosen}
          onEnvironmentChange={setChosen}
          mint={mint}
          onMinted={(created) => {
            setMinted(created);
            onCreated(created.sdk_key.environment_key);
          }}
        />
      ) : (
        <SdkKeySecret
          secret={minted.secret}
          onDone={() => {
            setMinted(null);
            setOpen(false);
          }}
        />
      )}
    </Dialog>
  );
}

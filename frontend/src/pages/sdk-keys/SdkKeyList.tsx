/**
 * One environment's SDK keys, revoked ones included.
 */

import { errorMessage } from '@webbpulse/api-client';
import { Count, useInfiniteList, useMutationWithRefetch } from '@webbpulse/api-client/react';
import {
  Badge,
  Button,
  ConfirmDialog,
  EmptyState,
  LoadError,
  SkeletonRows,
  Table,
  useToast,
  type TableColumn,
} from '@webbpulse/ui';
import { useEffect, useRef, useState } from 'react';

import { useFlagvaneApi } from '../../api/context';
import { infinitePageFetcher } from '../../api/flagvane';
import { queryKeys } from '../../api/query-keys';
import type { Environment, SdkKey } from '../../api/schemas';
import { isProductionEnvironment } from '../../components/environments';
import { ErrorList } from '../../components/ErrorList';
import { ListEnd } from '../../components/ListEnd';
import { KEY_KIND_LABELS } from './key-kinds';

/** How a key's dates are shown. */
const KEY_DATE_FORMAT = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' });

/** Props of {@link KeyDate}. */
interface KeyDateProps {
  /** The moment, as the API sends it. */
  at: string;
}

/**
 * Renders a date.
 *
 * @param props - The moment.
 * @returns The date.
 */
function KeyDate({ at }: KeyDateProps) {
  return <time dateTime={at}>{KEY_DATE_FORMAT.format(new Date(at))}</time>;
}

/** What the signed-in user may do to the listed keys. */
interface KeyControls {
  /** The keys' environment. */
  environment: Environment;
  /** Whether the user may revoke keys. */
  canWrite: boolean;
  /** The id of the key being revoked, or null when none is. */
  revoking: string | null;
  /** Revokes a key. */
  onRevoke: (sdkKey: SdkKey) => Promise<void>;
}

/** Props of {@link RevokeButton}. */
interface RevokeButtonProps extends Omit<KeyControls, 'canWrite'> {
  /** The row's key. */
  sdkKey: SdkKey;
}

/**
 * Renders the button revoking a key, once confirmed.
 *
 * @param props - The key and what is in flight.
 * @returns The button.
 */
function RevokeButton({ sdkKey, environment, revoking, onRevoke }: RevokeButtonProps) {
  return (
    <ConfirmDialog
      title={`Revoke ${sdkKey.name}?`}
      variant="destructive"
      confirmLabel="Revoke"
      onConfirm={() => onRevoke(sdkKey)}
      trigger={
        <Button
          size="sm"
          variant="destructive-outline"
          loading={revoking === sdkKey.id}
          disabled={revoking !== null}
          aria-label={`Revoke ${sdkKey.name} (${sdkKey.prefix})`}
        >
          Revoke
        </Button>
      }
    >
      {isProductionEnvironment(environment) ? 'This key serves a production environment. ' : null}
      Apps using it stop getting flag updates. A revoked key cannot be restored, so create its
      replacement first.
    </ConfirmDialog>
  );
}

/**
 * Builds the table's columns: the key with its prefix, its kind, when it was
 * created, its state and, for users who may revoke it, the action.
 *
 * @param controls - What the user may do and what is in flight.
 * @returns The columns.
 */
function keyColumns({ canWrite, ...controls }: KeyControls): TableColumn<SdkKey>[] {
  const columns: TableColumn<SdkKey>[] = [
    {
      key: 'key',
      header: 'Key',
      cell: (sdkKey) => (
        <span className="fv-flag-name">
          {sdkKey.name}
          <code className="fv-flag-key">{sdkKey.prefix}…</code>
        </span>
      ),
    },
    { key: 'kind', header: 'Kind', cell: (sdkKey) => KEY_KIND_LABELS[sdkKey.kind] },
    {
      key: 'created',
      header: 'Created',
      cell: (sdkKey) => <KeyDate at={sdkKey.created_at} />,
    },
    {
      key: 'state',
      header: 'State',
      cell: (sdkKey) =>
        sdkKey.revoked_at === null ? (
          <Badge variant="success">Active</Badge>
        ) : (
          <span className="fv-row-actions">
            <Badge variant="neutral">Revoked</Badge>
            <KeyDate at={sdkKey.revoked_at} />
          </span>
        ),
    },
  ];
  if (canWrite) {
    columns.push({
      key: 'actions',
      header: 'Actions',
      cell: (sdkKey) =>
        sdkKey.revoked_at === null ? <RevokeButton {...controls} sdkKey={sdkKey} /> : null,
    });
  }
  return columns;
}

/** Props of {@link SdkKeyTable}. */
interface SdkKeyTableProps extends KeyControls {
  /** The keys read so far. */
  rows: readonly SdkKey[];
}

/**
 * Renders the keys read so far.
 *
 * @param props - The keys and what the user may do to them.
 * @returns The table.
 */
function SdkKeyTable({ rows, ...controls }: SdkKeyTableProps) {
  return (
    <Table
      label={`SDK keys of ${controls.environment.name}`}
      rows={rows}
      rowKey={(sdkKey) => sdkKey.id}
      columns={keyColumns(controls)}
    />
  );
}

/** Props of {@link SdkKeyList}. */
export interface SdkKeyListProps {
  /** The org id. */
  org: string;
  /** The project key. */
  project: string;
  /** The environment whose keys are listed. */
  environment: Environment;
  /** Whether the user may revoke keys. */
  canWrite: boolean;
}

/**
 * Renders an environment's SDK keys, reading further pages as the end of the
 * list comes into view. Revoked keys stay listed.
 *
 * @param props - The environment and what the user may do.
 * @returns The list.
 */
export function SdkKeyList({ org, project, environment, canWrite }: SdkKeyListProps) {
  const api = useFlagvaneApi();
  const toast = useToast();
  const [revoking, setRevoking] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const keepFocus = useRef(false);
  const queryKey = queryKeys.sdkKeys(org, project, environment.key);
  const { sentinelRef, ...keys } = useInfiniteList({
    queryKey,
    fetchPage: infinitePageFetcher((options) =>
      api.listSdkKeys(org, project, environment.key, options),
    ),
  });
  const revoke = useMutationWithRefetch(
    (keyId: string) => api.revokeSdkKey(org, project, environment.key, keyId),
    queryKey,
  );
  const { items } = keys;

  useEffect(() => {
    if (keepFocus.current && document.activeElement === document.body) {
      keepFocus.current = false;
      listRef.current?.focus();
    }
  }, [items]);

  /**
   * Revokes a key and says so. Focus moves to the list as the pressed button
   * leaves its row.
   *
   * @param sdkKey - The key.
   */
  const revokeKey = async (sdkKey: SdkKey): Promise<void> => {
    setRevoking(sdkKey.id);
    keepFocus.current = true;
    try {
      await revoke.mutate(sdkKey.id);
      toast.show(`${sdkKey.name} was revoked.`);
    } catch {
      keys.refetch();
    } finally {
      setRevoking(null);
    }
  };

  const rows = items ?? [];
  return (
    <div role="group" aria-label="SDK key list" ref={listRef} tabIndex={-1}>
      <ErrorList
        messages={
          revoke.error === null
            ? []
            : [errorMessage(revoke.error, 'The SDK key could not be revoked.')]
        }
      />
      {keys.isLoading ? <SkeletonRows label="Loading SDK keys" /> : null}
      {keys.error !== null && items === null ? (
        <LoadError
          message={errorMessage(keys.error, 'The SDK keys could not be loaded.')}
          onRetry={keys.retry}
        />
      ) : null}
      {rows.length > 0 ? (
        <>
          <p className="fv-meta">
            SDK keys: <Count {...keys} />
          </p>
          <SdkKeyTable
            rows={rows}
            environment={environment}
            canWrite={canWrite}
            revoking={revoking}
            onRevoke={revokeKey}
          />
        </>
      ) : null}
      {items?.length === 0 && !keys.hasMore ? (
        <EmptyState
          title={`${environment.name} has no SDK keys.`}
          message="An app needs a key to read this environment's flags."
        />
      ) : null}
      {items === null ? null : (
        <ListEnd
          list={keys}
          sentinelRef={sentinelRef}
          loadingLabel="Loading more SDK keys"
          errorFallback="More SDK keys could not be loaded."
        />
      )}
    </div>
  );
}

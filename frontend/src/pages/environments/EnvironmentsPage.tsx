/**
 * A project's environments: create, edit, archive and restore them.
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
  Switch,
  Table,
  useToast,
  type TableColumn,
} from '@webbpulse/ui';
import { useEffect, useRef, useState } from 'react';

import { useFlagvaneApi } from '../../api/context';
import { isVersionConflict } from '../../api/errors';
import { infinitePageFetcher } from '../../api/flagvane';
import { useOrgPermission } from '../../api/org-permission';
import { queryKeys } from '../../api/query-keys';
import type { Environment } from '../../api/schemas';
import { BillingLapsedNotice } from '../../components/BillingLapsedNotice';
import { isProductionEnvironment } from '../../components/environments';
import { ErrorList } from '../../components/ErrorList';
import { ListEnd } from '../../components/ListEnd';
import { PageHeader } from '../../components/PageHeader';
import { useRouteParam } from '../../routes';
import { environmentReads } from './environment-writes';
import { EnvironmentCreateDialog } from './EnvironmentCreateDialog';
import { EnvironmentEditDialog } from './EnvironmentEditDialog';

/** What the signed-in user may do to the listed environments. */
interface EnvironmentControls {
  /** The org id. */
  org: string;
  /** Whether the user may change environments. */
  canWrite: boolean;
  /** The key of the environment being archived or restored, or null when none is. */
  changing: string | null;
  /** Archives a live environment, or restores an archived one. */
  onChange: (environment: Environment) => Promise<void>;
}

/** Props of {@link EnvironmentActions}. */
interface EnvironmentActionsProps extends Omit<EnvironmentControls, 'canWrite'> {
  /** The row's environment. */
  environment: Environment;
}

/**
 * Renders a row's buttons: restore for an archived environment, otherwise edit
 * and archive.
 *
 * @param props - The environment and what is in flight.
 * @returns The buttons.
 */
function EnvironmentActions({ org, environment, changing, onChange }: EnvironmentActionsProps) {
  const button = {
    size: 'sm',
    loading: changing === environment.key,
    disabled: changing !== null,
  } as const;
  if (environment.archived) {
    return (
      <Button
        {...button}
        variant="outline"
        aria-label={`Restore ${environment.name}`}
        onClick={() => {
          void onChange(environment);
        }}
      >
        Restore
      </Button>
    );
  }
  return (
    <div className="fv-row-actions">
      <EnvironmentEditDialog org={org} environment={environment} />
      <ConfirmDialog
        title={`Archive ${environment.name}?`}
        variant="destructive"
        confirmLabel="Archive"
        onConfirm={() => onChange(environment)}
        trigger={
          <Button
            {...button}
            variant="destructive-outline"
            aria-label={`Archive ${environment.name}`}
          >
            Archive
          </Button>
        }
      >
        {isProductionEnvironment(environment) ? 'This is a production environment. ' : null}
        Its SDK keys stop serving straight away, so apps using them stop getting flag updates.
        Nothing is deleted: restore the environment to serve again.
      </ConfirmDialog>
    </div>
  );
}

/**
 * Builds the table's columns: the environment with its key, its description,
 * its state and, for users who may change it, the actions.
 *
 * @param controls - What the user may do and what is in flight.
 * @returns The columns.
 */
function environmentColumns({
  canWrite,
  ...controls
}: EnvironmentControls): TableColumn<Environment>[] {
  const columns: TableColumn<Environment>[] = [
    {
      key: 'environment',
      header: 'Environment',
      cell: (environment) => (
        <span className="fv-flag-name">
          {environment.name}
          <code className="fv-flag-key">{environment.key}</code>
        </span>
      ),
    },
    {
      key: 'description',
      header: 'Description',
      cell: (environment) => environment.description,
    },
    {
      key: 'state',
      header: 'State',
      cell: (environment) =>
        environment.archived ? (
          <Badge variant="neutral">Archived</Badge>
        ) : (
          <Badge variant="success">Serving</Badge>
        ),
    },
  ];
  if (canWrite) {
    columns.push({
      key: 'actions',
      header: 'Actions',
      cell: (environment) => <EnvironmentActions {...controls} environment={environment} />,
    });
  }
  return columns;
}

/** Props of {@link EnvironmentTable}. */
interface EnvironmentTableProps extends EnvironmentControls {
  /** The project key. */
  project: string;
  /** The environments read so far. */
  rows: readonly Environment[];
}

/**
 * Renders the environments read so far.
 *
 * @param props - The environments and what the user may do to them.
 * @returns The table.
 */
function EnvironmentTable({ project, rows, ...controls }: EnvironmentTableProps) {
  return (
    <Table
      label={`Environments in ${project}`}
      rows={rows}
      rowKey={(environment) => environment.key}
      columns={environmentColumns(controls)}
    />
  );
}

/**
 * Renders the project's environments, reading further pages as the end of the
 * list comes into view. An environment someone else changed meanwhile is not
 * archived or restored; the list is read again instead.
 *
 * @returns The page.
 */
export function EnvironmentsPage() {
  const api = useFlagvaneApi();
  const toast = useToast();
  const org = useRouteParam('org');
  const project = useRouteParam('project');
  const canWrite = useOrgPermission(org, 'data:write');
  const [includeArchived, setIncludeArchived] = useState(false);
  const [changing, setChanging] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const keepFocus = useRef(false);
  const { sentinelRef, ...environments } = useInfiniteList({
    queryKey: queryKeys.environmentList(org, project, includeArchived),
    fetchPage: infinitePageFetcher((options) =>
      api.listEnvironments(org, project, { ...options, includeArchived }),
    ),
  });
  const change = useMutationWithRefetch(
    ({ key, version, archived }: Environment) =>
      archived
        ? api.restoreEnvironment(org, project, key, version)
        : api.archiveEnvironment(org, project, key, version),
    environmentReads(org, project),
  );
  const { items } = environments;

  useEffect(() => {
    if (keepFocus.current && document.activeElement === document.body) {
      keepFocus.current = false;
      listRef.current?.focus();
    }
  }, [items]);

  /**
   * Archives or restores an environment and says so, reading the list again
   * when it is refused. Focus moves to the list if the pressed button leaves
   * with its row.
   *
   * @param environment - The environment, as last read.
   */
  const changeEnvironment = async (environment: Environment): Promise<void> => {
    setChanging(environment.key);
    keepFocus.current = true;
    try {
      const { archived } = await change.mutate(environment);
      toast.show(`${environment.name} was ${archived ? 'archived' : 'restored'}.`);
    } catch {
      environments.refetch();
    } finally {
      setChanging(null);
    }
  };

  const conflicted = isVersionConflict(change.error);
  const failures =
    change.error === null || conflicted
      ? []
      : [errorMessage(change.error, 'The environment could not be changed.')];
  const rows = items ?? [];

  return (
    <section className="fv-environments">
      <PageHeader
        title="Environments"
        description={
          <>
            Project <code>{project}</code>
          </>
        }
        actions={
          canWrite === true ? <EnvironmentCreateDialog org={org} project={project} /> : undefined
        }
        toolbar={
          <label className="fv-switch-label">
            <Switch checked={includeArchived} onCheckedChange={setIncludeArchived} />
            Show archived
          </label>
        }
      />
      {canWrite === false ? (
        <p className="fv-meta">Your role can view environments but not change them.</p>
      ) : null}
      {conflicted ? (
        <div role="alert" className="fv-conflict">
          <p>
            Someone else changed this environment, so nothing was changed. The list below has been
            reloaded.
          </p>
        </div>
      ) : null}
      <ErrorList messages={failures} />
      <BillingLapsedNotice org={org} errors={[change.error]} />
      <div role="group" aria-label="Environment list" ref={listRef} tabIndex={-1}>
        {environments.isLoading ? <SkeletonRows label="Loading environments" /> : null}
        {environments.error !== null && items === null ? (
          <LoadError
            message={errorMessage(environments.error, 'The environments could not be loaded.')}
            onRetry={environments.retry}
          />
        ) : null}
        {rows.length > 0 ? (
          <>
            <p className="fv-meta">
              Environments: <Count {...environments} />
            </p>
            <EnvironmentTable
              org={org}
              project={project}
              rows={rows}
              canWrite={canWrite === true}
              changing={changing}
              onChange={changeEnvironment}
            />
          </>
        ) : null}
        {items?.length === 0 && !environments.hasMore ? (
          <EmptyState
            title={
              includeArchived
                ? 'This project has no environments.'
                : 'This project has no live environments.'
            }
            message="Flags are served per environment, such as staging or production."
          />
        ) : null}
        {items === null ? null : (
          <ListEnd
            list={environments}
            sentinelRef={sentinelRef}
            loadingLabel="Loading more environments"
            errorFallback="More environments could not be loaded."
          />
        )}
      </div>
    </section>
  );
}

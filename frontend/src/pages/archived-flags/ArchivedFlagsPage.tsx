/**
 * A project's archived flags, each with a button restoring it.
 */

import { errorMessage } from '@webbpulse/api-client';
import { Count, useInfiniteList, useMutationWithRefetch } from '@webbpulse/api-client/react';
import {
  Button,
  EmptyState,
  LoadError,
  SkeletonRows,
  Table,
  useToast,
  type TableColumn,
} from '@webbpulse/ui';
import { useRef, useState } from 'react';

import { useFlagvaneApi } from '../../api/context';
import { isVersionConflict } from '../../api/errors';
import { useOrgPermission } from '../../api/org-permission';
import { queryKeys } from '../../api/query-keys';
import type { Flag } from '../../api/schemas';
import { BillingLapsedNotice } from '../../components/BillingLapsedNotice';
import { ErrorList } from '../../components/ErrorList';
import { PageHeader } from '../../components/PageHeader';
import { useRouteParam } from '../../routes';

/** Formats the day a flag was archived, in the reader's locale. */
const ARCHIVED_FORMAT = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' });

/** What the signed-in user may do to the archived flags. */
interface RestoreControls {
  /** Whether the user may restore flags. */
  canRestore: boolean;
  /** The key of the flag being restored, or null when none is. */
  restoring: string | null;
  /** Called with a flag to restore. */
  onRestore: (flag: Flag) => void;
}

/**
 * Builds the table's columns: the flag with its key, the day it was archived
 * and, for users who may restore flags, the restore button. An archived flag
 * refuses every other change, so its last update is when it was archived.
 *
 * @param controls - What the user may do and what is in flight.
 * @returns The columns.
 */
function archivedFlagColumns({
  canRestore,
  restoring,
  onRestore,
}: RestoreControls): TableColumn<Flag>[] {
  const columns: TableColumn<Flag>[] = [
    {
      key: 'flag',
      header: 'Flag',
      cell: (flag) => (
        <span className="fv-flag-name">
          {flag.name}
          <code className="fv-flag-key">{flag.key}</code>
        </span>
      ),
    },
    {
      key: 'archived',
      header: 'Archived',
      cell: (flag) => (
        <time dateTime={flag.updated_at}>{ARCHIVED_FORMAT.format(new Date(flag.updated_at))}</time>
      ),
    },
  ];
  if (canRestore) {
    columns.push({
      key: 'restore',
      header: 'Actions',
      cell: (flag) => (
        <Button
          variant="outline"
          size="sm"
          aria-label={`Restore ${flag.name}`}
          loading={restoring === flag.key}
          disabled={restoring !== null}
          onClick={() => {
            onRestore(flag);
          }}
        >
          Restore
        </Button>
      ),
    });
  }
  return columns;
}

/**
 * Renders the project's archived flags, reading further pages as the end of
 * the list comes into view. A flag someone else changed meanwhile is not
 * restored; the list is read again instead.
 *
 * @returns The page.
 */
export function ArchivedFlagsPage() {
  const api = useFlagvaneApi();
  const toast = useToast();
  const org = useRouteParam('org');
  const project = useRouteParam('project');
  const canRestore = useOrgPermission(org, 'data:write') === true;
  const [restoring, setRestoring] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const { sentinelRef, ...flags } = useInfiniteList<Flag>({
    queryKey: queryKeys.archivedFlags(org, project),
    fetchPage: async (cursor, { signal }) => {
      const page = await api.listFlags(org, project, {
        archived: 'only',
        signal,
        ...(cursor === undefined ? {} : { cursor }),
      });
      return {
        items: page.items,
        next_cursor: page.cursor,
        total: null,
        total_is_lower_bound: false,
      };
    },
  });
  const restore = useMutationWithRefetch(
    (flag: Flag) => api.restoreFlag(org, project, flag.key, flag.version),
    [queryKeys.flags(org, project), queryKeys.archivedFlags(org, project)],
  );

  /**
   * Restores a flag and says so, reading the list again when it is refused.
   * Focus moves to the list, since the pressed button leaves with its row.
   *
   * @param flag - The flag, as last read.
   */
  const restoreFlag = async (flag: Flag): Promise<void> => {
    setRestoring(flag.key);
    try {
      await restore.mutate(flag);
      toast.show(`${flag.name} was restored.`);
    } catch {
      flags.refetch();
    } finally {
      setRestoring(null);
      listRef.current?.focus();
    }
  };

  const conflicted = isVersionConflict(restore.error);
  const failures =
    restore.error === null || conflicted
      ? []
      : [errorMessage(restore.error, 'The flag could not be restored.')];
  const rows = flags.items ?? [];

  return (
    <section className="fv-flags">
      <PageHeader
        title="Archived flags"
        description={
          <>
            Project <code>{project}</code>
          </>
        }
      />
      {conflicted ? (
        <div role="alert" className="fv-conflict">
          <p>
            Someone else changed this flag, so it was not restored. The list below has been
            reloaded.
          </p>
        </div>
      ) : null}
      <ErrorList messages={failures} />
      <BillingLapsedNotice org={org} errors={[restore.error]} />
      <div role="group" aria-label="Archived flag list" ref={listRef} tabIndex={-1}>
        {rows.length > 0 ? (
          <>
            <p className="fv-meta">
              Archived flags: <Count {...flags} />
            </p>
            <Table
              label={`Archived flags in ${project}`}
              rows={rows}
              rowKey={(flag) => flag.key}
              columns={archivedFlagColumns({
                canRestore,
                restoring,
                onRestore: (flag) => {
                  void restoreFlag(flag);
                },
              })}
            />
          </>
        ) : null}
        {flags.items?.length === 0 && !flags.hasMore ? (
          <EmptyState
            title="This project has no archived flags."
            message="A flag you archive is listed here, and can be restored."
          />
        ) : null}
        {flags.isLoading || flags.isFetchingNext ? (
          <SkeletonRows label="Loading archived flags" />
        ) : null}
        {flags.error === null ? null : (
          <LoadError
            message={errorMessage(flags.error, 'The archived flags could not be loaded.')}
            onRetry={flags.retry}
          />
        )}
        {flags.hasMore ? <div ref={sentinelRef} /> : null}
      </div>
    </section>
  );
}

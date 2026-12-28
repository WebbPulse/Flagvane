/**
 * The end of an infinitely scrolled list: what reads its next page, and what
 * says that page is on its way or failed.
 */

import { errorMessage } from '@webbpulse/api-client';
import type { InfiniteListResult } from '@webbpulse/api-client/react';
import { LoadError, SkeletonRows } from '@webbpulse/ui';

/** The state of a list, without its rows, that its end draws. */
export type ListEndState = Pick<
  InfiniteListResult<unknown>,
  'hasMore' | 'isFetchingNext' | 'error' | 'retry' | 'refetch'
>;

/** Props of {@link ListEnd}. */
export interface ListEndProps {
  /** The list's paging state. */
  list: ListEndState;
  /** The list's sentinel ref, which reads the next page once in view. */
  sentinelRef: InfiniteListResult<unknown>['sentinelRef'];
  /** Names the wait for a further page. */
  loadingLabel: string;
  /** Says what failed when the error carries no message of its own. */
  errorFallback: string;
}

/**
 * Renders the sentinel while pages remain, a skeleton while one is read, and
 * the failure with a retry. A retry reads the page that failed, or the whole
 * list when every page had been read and only a refresh failed.
 *
 * @param props - The list's state, its sentinel ref and its wording.
 * @returns The list's end.
 */
export function ListEnd({ list, sentinelRef, loadingLabel, errorFallback }: ListEndProps) {
  return (
    <>
      {list.isFetchingNext ? <SkeletonRows label={loadingLabel} /> : null}
      {list.error === null ? null : (
        <LoadError
          message={errorMessage(list.error, errorFallback)}
          onRetry={list.hasMore ? list.retry : list.refetch}
        />
      )}
      {list.hasMore ? <div ref={sentinelRef} /> : null}
    </>
  );
}

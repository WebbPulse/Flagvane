/**
 * The environments a key can be listed for or created in.
 */

import { useInfiniteList } from '@webbpulse/api-client/react';
import { useEffect } from 'react';

import { useFlagvaneApi } from '../../api/context';
import { infinitePageFetcher } from '../../api/flagvane';
import { queryKeys } from '../../api/query-keys';
import type { Environment } from '../../api/schemas';

/** What {@link useLiveEnvironments} returns. */
export interface LiveEnvironments {
  /** Every live environment, or null until all of them are read. */
  environments: readonly Environment[] | null;
  /** Why they could not be read, or null. */
  error: unknown;
  /** Tries the failed read again. */
  retry: () => void;
}

/**
 * Reads every live environment of a project, page after page, because a picker
 * that offered only the first page would hide the rest.
 *
 * @param org - The org id.
 * @param project - The project key.
 * @returns The environments and the read's state.
 */
export function useLiveEnvironments(org: string, project: string): LiveEnvironments {
  const api = useFlagvaneApi();
  const { items, hasMore, isFetchingNext, error, fetchNext, retry } = useInfiniteList({
    queryKey: queryKeys.environmentList(org, project, false),
    fetchPage: infinitePageFetcher((options) => api.listEnvironments(org, project, options)),
  });
  const readsOn = items !== null && hasMore && !isFetchingNext && error === null;

  useEffect(() => {
    if (readsOn) {
      fetchNext();
    }
  }, [readsOn, fetchNext]);

  return { environments: hasMore ? null : items, error, retry };
}

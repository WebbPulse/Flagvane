/**
 * Cache upkeep for the console's paged lists after a write made off the list's page.
 */

import type { QueryKey } from '@webbpulse/api-client';
import { setPolledQueryData } from '@webbpulse/api-client/react';

/**
 * Drops the rows a paged list holds in the shared cache, so the list reads page one afresh
 * the next time it mounts. A polled `usePagedList` mounted again on a cached key draws the
 * held rows and waits for its next poll even when the key was invalidated, so a write made
 * on another page calls this before navigating back to the list.
 *
 * @param key - The paged list's query key.
 */
export function forgetPagedList(key: QueryKey): void {
  setPolledQueryData<null>(key, null);
}

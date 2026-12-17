/**
 * React context carrying the management API client to the console's pages.
 */

import { createContext, useContext } from 'react';

import type { FlagvaneApi } from './flagvane';

/** The API client the console's pages read and write through. */
export const FlagvaneApiContext = createContext<FlagvaneApi | null>(null);

/**
 * Returns the management API client provided above the caller.
 *
 * @returns The client.
 * @throws Error When no client is provided.
 */
export function useFlagvaneApi(): FlagvaneApi {
  const api = useContext(FlagvaneApiContext);
  if (api === null) {
    throw new Error('useFlagvaneApi needs a FlagvaneApiContext provider above it.');
  }
  return api;
}

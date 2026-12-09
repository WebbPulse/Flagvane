/**
 * React bindings for Flagvane: a provider that shares one {@link FlagvaneClient} with a component
 * tree, and hooks that evaluate flags and re-render when a new config snapshot loads.
 *
 * This entry point is `flagvane/react`. React is an optional peer dependency, needed only here;
 * the main `flagvane` entry point never imports it.
 *
 * @packageDocumentation
 */

import {
  createContext,
  createElement,
  useCallback,
  useContext,
  useSyncExternalStore,
  type ReactElement,
  type ReactNode,
} from 'react';

import type { FlagvaneClient } from './client.js';
import type { EvaluationDetails } from './details.js';
import type { EvaluationContext, JSONValue } from './evaluation/index.js';

const ClientContext = createContext<FlagvaneClient | null>(null);

/**
 * Props for {@link FlagvaneProvider}.
 */
export interface FlagvaneProviderProps {
  /** The client the hooks below this provider evaluate with. The caller owns its lifecycle. */
  readonly client: FlagvaneClient;
  /** The component tree that can use the hooks. */
  readonly children?: ReactNode;
}

/**
 * Makes a {@link FlagvaneClient} available to the Flagvane hooks in its subtree.
 *
 * The provider neither creates nor closes the client: create it once, outside rendering, and
 * close it when the application no longer needs it.
 *
 * @param props - The client and the subtree.
 * @returns The subtree, with the client in context.
 */
export function FlagvaneProvider(props: FlagvaneProviderProps): ReactElement {
  return createElement(ClientContext.Provider, { value: props.client }, props.children);
}

/**
 * Reads the client from the nearest {@link FlagvaneProvider}.
 *
 * @returns The provided client.
 * @throws Error When no `FlagvaneProvider` is above the calling component.
 */
export function useFlagvaneClient(): FlagvaneClient {
  const client = useContext(ClientContext);
  if (client === null) {
    throw new Error('Flagvane hooks must be used inside a FlagvaneProvider');
  }
  return client;
}

/**
 * Returns the provided client and re-renders the caller whenever a new snapshot loads.
 *
 * @returns The provided client.
 * @throws Error When no `FlagvaneProvider` is above the calling component.
 */
function useLiveClient(): FlagvaneClient {
  const client = useFlagvaneClient();
  const subscribe = useCallback((onChange: () => void) => client.subscribe(onChange), [client]);
  const configVersion = (): number | null => client.configVersion;
  useSyncExternalStore(subscribe, configVersion, configVersion);
  return client;
}

/**
 * Evaluates a flag with how its value was decided, re-rendering when a new snapshot loads.
 *
 * The default's type selects the evaluation: a boolean, string or number default evaluates the
 * flag as that type and returns the default on a `TYPE_MISMATCH`; any other JSON default (an
 * object, an array or `null`) evaluates it as JSON and accepts whatever value it serves.
 *
 * @param flagKey - The flag key.
 * @param defaultValue - Returned when the flag cannot be evaluated or serves the wrong type.
 * @param context - The evaluation context; defaults to an anonymous user.
 * @returns The value with its variation index, reason, rule id and error code.
 * @throws Error When no `FlagvaneProvider` is above the calling component.
 */
export function useFlagDetails(
  flagKey: string,
  defaultValue: boolean,
  context?: EvaluationContext,
): EvaluationDetails<boolean>;
export function useFlagDetails(
  flagKey: string,
  defaultValue: string,
  context?: EvaluationContext,
): EvaluationDetails<string>;
export function useFlagDetails(
  flagKey: string,
  defaultValue: number,
  context?: EvaluationContext,
): EvaluationDetails<number>;
export function useFlagDetails(
  flagKey: string,
  defaultValue: JSONValue,
  context?: EvaluationContext,
): EvaluationDetails<JSONValue>;
export function useFlagDetails(
  flagKey: string,
  defaultValue: JSONValue,
  context?: EvaluationContext,
): EvaluationDetails<JSONValue> {
  const client = useLiveClient();
  if (typeof defaultValue === 'boolean') {
    return client.booleanDetails(flagKey, defaultValue, context);
  }
  if (typeof defaultValue === 'string') {
    return client.stringDetails(flagKey, defaultValue, context);
  }
  if (typeof defaultValue === 'number') {
    return client.numberDetails(flagKey, defaultValue, context);
  }
  return client.jsonDetails(flagKey, defaultValue, context);
}

/**
 * Evaluates a flag, re-rendering when a new snapshot loads.
 *
 * The default's type selects the evaluation, as for {@link useFlagDetails}.
 *
 * @param flagKey - The flag key.
 * @param defaultValue - Returned when the flag cannot be evaluated or serves the wrong type.
 * @param context - The evaluation context; defaults to an anonymous user.
 * @returns The served value or the default.
 * @throws Error When no `FlagvaneProvider` is above the calling component.
 */
export function useFlag(
  flagKey: string,
  defaultValue: boolean,
  context?: EvaluationContext,
): boolean;
export function useFlag(flagKey: string, defaultValue: string, context?: EvaluationContext): string;
export function useFlag(flagKey: string, defaultValue: number, context?: EvaluationContext): number;
export function useFlag(
  flagKey: string,
  defaultValue: JSONValue,
  context?: EvaluationContext,
): JSONValue;
export function useFlag(
  flagKey: string,
  defaultValue: JSONValue,
  context?: EvaluationContext,
): JSONValue {
  return useFlagDetails(flagKey, defaultValue, context).value;
}

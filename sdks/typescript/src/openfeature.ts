/**
 * OpenFeature providers backed by {@link FlagvaneClient}, for `@openfeature/server-sdk` and
 * `@openfeature/web-sdk`.
 *
 * Import this module as `flagvane/openfeature`. It needs `@openfeature/core`, which both
 * OpenFeature SDKs require as a peer, so the main `flagvane` entry point never pulls it in.
 *
 * @packageDocumentation
 */

import {
  ErrorCode,
  type EvaluationContext,
  type EvaluationContextValue,
  type FlagMetadata,
  type JsonValue,
  type ProviderMetadata,
  type ResolutionDetails,
} from '@openfeature/core';

import type { FlagvaneClient } from './client.js';
import type { EvaluationDetails, FlagErrorCode } from './details.js';
import type {
  ContextPartConfig,
  EvaluationContext as FlagvaneContext,
  JSONValue,
  MultiContextConfig,
  SingleContextConfig,
} from './evaluation/index.js';

/**
 * The name both providers report in their metadata.
 */
export const PROVIDER_NAME = 'Flagvane';

/**
 * The default time `initialize` waits for the client's first poll, in milliseconds.
 */
export const DEFAULT_READY_TIMEOUT_MS = 10_000;

const KIND_ATTRIBUTE = 'kind';
const MULTI_KIND = 'multi';
const TARGETING_KEY = 'targetingKey';

/**
 * Settings for the OpenFeature providers.
 */
export interface FlagvaneProviderOptions {
  /** The most milliseconds `initialize` waits for the client's first poll; defaults to 10 000. */
  readonly readyTimeoutMs?: number;
}

/**
 * Maps a Flagvane error code to the OpenFeature error code it reports.
 *
 * @param code - The Flagvane error code.
 * @returns The OpenFeature error code.
 */
function openFeatureErrorCode(code: FlagErrorCode): ErrorCode {
  switch (code) {
    case 'PROVIDER_NOT_READY':
      return ErrorCode.PROVIDER_NOT_READY;
    case 'FLAG_NOT_FOUND':
      return ErrorCode.FLAG_NOT_FOUND;
    case 'TYPE_MISMATCH':
      return ErrorCode.TYPE_MISMATCH;
    case 'INVALID_CONTEXT':
      return ErrorCode.INVALID_CONTEXT;
    case 'MALFORMED_FLAG':
    case 'MALFORMED_SEGMENT':
      return ErrorCode.PARSE_ERROR;
    default:
      return ErrorCode.GENERAL;
  }
}

/**
 * Converts an OpenFeature context value to JSON, writing dates as ISO 8601.
 *
 * @param value - The context value.
 * @returns The JSON value.
 */
function toJson(value: EvaluationContextValue): JSONValue {
  if (value instanceof Date) {
    return value.toISOString();
  }
  if (Array.isArray(value)) {
    return value.map(toJson);
  }
  if (typeof value === 'object' && value !== null) {
    return Object.fromEntries(Object.entries(value).map(([name, item]) => [name, toJson(item)]));
  }
  return value;
}

/**
 * Reports whether a context value is a nested attribute object rather than a date, list or
 * primitive.
 *
 * @param value - The context value.
 * @returns Whether it is an attribute object.
 */
function isAttributeObject(
  value: EvaluationContextValue,
): value is { [key: string]: EvaluationContextValue } {
  return (
    typeof value === 'object' && value !== null && !Array.isArray(value) && !(value instanceof Date)
  );
}

/**
 * Converts attributes to JSON, leaving out the named members.
 *
 * @param attributes - The attributes.
 * @param omit - Member names to leave out.
 * @returns The converted attributes.
 */
function attributesOf(
  attributes: { [key: string]: EvaluationContextValue },
  omit: readonly string[],
): { [name: string]: JSONValue } {
  return Object.fromEntries(
    Object.entries(attributes)
      .filter(([name]) => !omit.includes(name))
      .map(([name, value]) => [name, toJson(value)]),
  );
}

/**
 * Converts one kind's attributes of a multi-kind context.
 *
 * @param value - The kind's attributes, with its targeting key under `targetingKey`.
 * @returns The context part.
 */
function contextPart(value: { [key: string]: EvaluationContextValue }): ContextPartConfig {
  const part: ContextPartConfig = { attributes: attributesOf(value, [TARGETING_KEY]) };
  const targetingKey = value[TARGETING_KEY];
  if (typeof targetingKey === 'string') {
    part.targetingKey = targetingKey;
  }
  return part;
}

/**
 * Converts an OpenFeature evaluation context to a Flagvane context.
 *
 * The `kind` attribute names the context kind and defaults to `user`. With `kind` set to
 * `multi`, every attribute whose value is an object becomes one kind's part, whose
 * `targetingKey` member is that part's targeting key.
 *
 * @param context - The OpenFeature context.
 * @returns The Flagvane context.
 */
export function toFlagvaneContext(context: EvaluationContext): FlagvaneContext {
  const kind = context[KIND_ATTRIBUTE];
  if (kind === MULTI_KIND) {
    const multi: MultiContextConfig = {
      kind: 'multi',
      contexts: Object.fromEntries(
        Object.entries(context).flatMap(([name, value]): [string, ContextPartConfig][] =>
          isAttributeObject(value) ? [[name, contextPart(value)]] : [],
        ),
      ),
    };
    return multi;
  }
  const single: SingleContextConfig = {
    attributes: attributesOf(context, [KIND_ATTRIBUTE, TARGETING_KEY]),
  };
  if (typeof kind === 'string') {
    single.kind = kind;
  }
  if (typeof context.targetingKey === 'string') {
    single.targetingKey = context.targetingKey;
  }
  return single;
}

/**
 * Converts Flagvane evaluation details to an OpenFeature resolution of the given value.
 *
 * @param details - The evaluation details.
 * @param value - The value to resolve to.
 * @returns The resolution, carrying the variation index as the variant and the rule id as
 *   metadata.
 */
function resolution<T>(details: EvaluationDetails<unknown>, value: T): ResolutionDetails<T> {
  const flagMetadata: FlagMetadata = details.ruleId === null ? {} : { rule_id: details.ruleId };
  const resolved: ResolutionDetails<T> = { value, reason: details.reason, flagMetadata };
  if (details.variationIndex !== null) {
    resolved.variant = String(details.variationIndex);
  }
  if (details.errorCode !== null) {
    resolved.errorCode = openFeatureErrorCode(details.errorCode);
    resolved.errorMessage = details.errorMessage ?? details.errorCode;
  }
  return resolved;
}

/**
 * Reports whether a served value is a JSON array or object of the same kind as the default.
 *
 * @param value - The served value.
 * @param defaultValue - The caller's default.
 * @returns Whether the value can stand in for the default.
 */
function isObjectLike<T extends JsonValue>(
  value: JSONValue,
  defaultValue: T,
): value is JSONValue & T {
  if (Array.isArray(defaultValue)) {
    return Array.isArray(value);
  }
  if (typeof defaultValue === 'object' && defaultValue !== null) {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
  }
  return false;
}

/**
 * Resolves flags synchronously through a client; shared by both providers.
 */
class Resolver {
  /** The provider's name. */
  readonly metadata: ProviderMetadata = { name: PROVIDER_NAME };

  /**
   * Creates the resolver.
   *
   * @param client - The client to resolve flags through.
   * @param readyTimeoutMs - The most milliseconds `initialize` waits for the first poll.
   */
  constructor(
    protected readonly client: FlagvaneClient,
    private readonly readyTimeoutMs: number,
  ) {}

  /**
   * Waits for the client's first poll; when offline, flags resolve to defaults until it
   * recovers.
   *
   * @returns Resolves once the first poll finished or the ready timeout passed.
   */
  async initialize(): Promise<void> {
    await this.client.waitUntilReady(this.readyTimeoutMs);
  }

  /**
   * Closes the client.
   *
   * @returns Resolves once the client stopped polling.
   */
  async onClose(): Promise<void> {
    await this.client.close();
  }

  /**
   * Resolves a boolean flag.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or is not a boolean.
   * @param context - The merged OpenFeature context.
   * @returns The resolution.
   */
  protected boolean(
    flagKey: string,
    defaultValue: boolean,
    context: EvaluationContext,
  ): ResolutionDetails<boolean> {
    const details = this.client.booleanDetails(flagKey, defaultValue, toFlagvaneContext(context));
    return resolution(details, details.value);
  }

  /**
   * Resolves a string flag.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or is not a string.
   * @param context - The merged OpenFeature context.
   * @returns The resolution.
   */
  protected string(
    flagKey: string,
    defaultValue: string,
    context: EvaluationContext,
  ): ResolutionDetails<string> {
    const details = this.client.stringDetails(flagKey, defaultValue, toFlagvaneContext(context));
    return resolution(details, details.value);
  }

  /**
   * Resolves a number flag.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or is not a number.
   * @param context - The merged OpenFeature context.
   * @returns The resolution.
   */
  protected number(
    flagKey: string,
    defaultValue: number,
    context: EvaluationContext,
  ): ResolutionDetails<number> {
    const details = this.client.numberDetails(flagKey, defaultValue, toFlagvaneContext(context));
    return resolution(details, details.value);
  }

  /**
   * Resolves an object flag: a JSON array or object of the same kind as the default.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or serves another kind.
   * @param context - The merged OpenFeature context.
   * @returns The resolution.
   */
  protected object<T extends JsonValue>(
    flagKey: string,
    defaultValue: T,
    context: EvaluationContext,
  ): ResolutionDetails<T> {
    const details = this.client.jsonDetails(flagKey, null, toFlagvaneContext(context));
    if (details.variationIndex === null) {
      return resolution(details, defaultValue);
    }
    if (isObjectLike(details.value, defaultValue)) {
      return resolution(details, details.value);
    }
    return {
      value: defaultValue,
      reason: 'ERROR',
      errorCode: ErrorCode.TYPE_MISMATCH,
      errorMessage: 'TYPE_MISMATCH',
    };
  }
}

/**
 * An OpenFeature provider for `@openfeature/server-sdk`.
 *
 * The provider owns the client's lifecycle: `initialize` waits for its first poll and `onClose`
 * closes it. Evaluation is local and never waits on the network.
 */
export class FlagvaneServerProvider extends Resolver {
  /** The OpenFeature paradigm this provider serves. */
  readonly runsOn = 'server';

  /**
   * Creates the provider.
   *
   * @param client - The client to resolve flags through.
   * @param options - The provider's settings.
   */
  constructor(client: FlagvaneClient, options: FlagvaneProviderOptions = {}) {
    super(client, options.readyTimeoutMs ?? DEFAULT_READY_TIMEOUT_MS);
  }

  /**
   * Resolves a boolean flag.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or is not a boolean.
   * @param context - The merged OpenFeature context.
   * @returns The resolution.
   */
  resolveBooleanEvaluation(
    flagKey: string,
    defaultValue: boolean,
    context: EvaluationContext,
  ): Promise<ResolutionDetails<boolean>> {
    return Promise.resolve(this.boolean(flagKey, defaultValue, context));
  }

  /**
   * Resolves a string flag.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or is not a string.
   * @param context - The merged OpenFeature context.
   * @returns The resolution.
   */
  resolveStringEvaluation(
    flagKey: string,
    defaultValue: string,
    context: EvaluationContext,
  ): Promise<ResolutionDetails<string>> {
    return Promise.resolve(this.string(flagKey, defaultValue, context));
  }

  /**
   * Resolves a number flag.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or is not a number.
   * @param context - The merged OpenFeature context.
   * @returns The resolution.
   */
  resolveNumberEvaluation(
    flagKey: string,
    defaultValue: number,
    context: EvaluationContext,
  ): Promise<ResolutionDetails<number>> {
    return Promise.resolve(this.number(flagKey, defaultValue, context));
  }

  /**
   * Resolves an object flag: a JSON array or object of the same kind as the default.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or serves another kind.
   * @param context - The merged OpenFeature context.
   * @returns The resolution.
   */
  resolveObjectEvaluation<T extends JsonValue>(
    flagKey: string,
    defaultValue: T,
    context: EvaluationContext,
  ): Promise<ResolutionDetails<T>> {
    return Promise.resolve(this.object(flagKey, defaultValue, context));
  }
}

/**
 * An OpenFeature provider for `@openfeature/web-sdk`.
 *
 * The provider owns the client's lifecycle: `initialize` waits for its first poll and `onClose`
 * closes it. Resolution is synchronous, as the web SDK requires, and evaluates the static
 * context the SDK passes on every call.
 */
export class FlagvaneWebProvider extends Resolver {
  /** The OpenFeature paradigm this provider serves. */
  readonly runsOn = 'client';

  /**
   * Creates the provider.
   *
   * @param client - The client to resolve flags through.
   * @param options - The provider's settings.
   */
  constructor(client: FlagvaneClient, options: FlagvaneProviderOptions = {}) {
    super(client, options.readyTimeoutMs ?? DEFAULT_READY_TIMEOUT_MS);
  }

  /**
   * Resolves a boolean flag.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or is not a boolean.
   * @param context - The static OpenFeature context.
   * @returns The resolution.
   */
  resolveBooleanEvaluation(
    flagKey: string,
    defaultValue: boolean,
    context: EvaluationContext,
  ): ResolutionDetails<boolean> {
    return this.boolean(flagKey, defaultValue, context);
  }

  /**
   * Resolves a string flag.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or is not a string.
   * @param context - The static OpenFeature context.
   * @returns The resolution.
   */
  resolveStringEvaluation(
    flagKey: string,
    defaultValue: string,
    context: EvaluationContext,
  ): ResolutionDetails<string> {
    return this.string(flagKey, defaultValue, context);
  }

  /**
   * Resolves a number flag.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or is not a number.
   * @param context - The static OpenFeature context.
   * @returns The resolution.
   */
  resolveNumberEvaluation(
    flagKey: string,
    defaultValue: number,
    context: EvaluationContext,
  ): ResolutionDetails<number> {
    return this.number(flagKey, defaultValue, context);
  }

  /**
   * Resolves an object flag: a JSON array or object of the same kind as the default.
   *
   * @param flagKey - The flag key.
   * @param defaultValue - Returned when the flag cannot be evaluated or serves another kind.
   * @param context - The static OpenFeature context.
   * @returns The resolution.
   */
  resolveObjectEvaluation<T extends JsonValue>(
    flagKey: string,
    defaultValue: T,
    context: EvaluationContext,
  ): ResolutionDetails<T> {
    return this.object(flagKey, defaultValue, context);
  }
}

/**
 * The typed client of the Flagvane management API: the signed-in user's orgs,
 * and the projects, environments, flags and per-environment flag configuration
 * under `/v1/orgs/{org}`, the environments' SDK keys, management evaluation
 * and org deletion. Billing goes through `@webbpulse/billing` on the same HTTP
 * client.
 */

import type { ApiClient, QueryParams } from '@webbpulse/api-client';
import type { InfinitePageFetcher, PageFetcher } from '@webbpulse/api-client/react';
import {
  parseOrgDeletionReceipt,
  parseOrgSummary,
  TenancyResponseError,
  type OrgDeletionReceipt,
  type OrgSummary,
} from '@webbpulse/tenancy';
import type { z } from 'zod';

import {
  environmentPageSchema,
  environmentSchema,
  flagEnvironmentSchema,
  flagPageSchema,
  evaluationSchema,
  flagSchema,
  mintedSdkKeySchema,
  projectPageSchema,
  projectSchema,
  sdkKeyPageSchema,
  sdkKeySchema,
  type Environment,
  type Evaluation,
  type EvaluationRequest,
  type Flag,
  type FlagCreate,
  type FlagEnvironment,
  type FlagEnvironmentUpdate,
  type FlagUpdate,
  type MintedSdkKey,
  type OrgCreate,
  type Page,
  type Project,
  type ResourceCreate,
  type ResourceUpdate,
  type SdkKey,
  type SdkKeyCreate,
} from './schemas';

/** The paging options of a list call. */
export interface ListOptions {
  /** The cursor of the previous page; omitted for the first page. */
  cursor?: string;
  /** The most items to return, 1 to 100. */
  limit?: number;
  /** Whether archived items are listed too. */
  includeArchived?: boolean;
  /** Aborts the request. */
  signal?: AbortSignal;
}

/** The paging options of the flag list. */
export interface FlagListOptions extends ListOptions {
  /** `only` lists archived flags and nothing else, whatever `includeArchived` says. */
  archived?: 'only';
}

/** The paging options of the SDK key list, which has no archived filter. */
export type SdkKeyListOptions = Omit<ListOptions, 'includeArchived'>;

/** Options of a single read. */
export interface ReadOptions {
  /** Aborts the request. */
  signal?: AbortSignal;
}

/** Everything the console reads and writes through the management API. */
export interface FlagvaneApi {
  /**
   * The HTTP client the shared tenancy and billing packages call the API
   * through, including the signed-in user's org list at `/me/orgs`.
   */
  readonly http: ApiClient;
  /** Creates an org; the signed-in user becomes its owner. */
  createOrg(body: OrgCreate): Promise<OrgSummary>;
  /** Lists one page of an org's projects. */
  listProjects(org: string, options?: ListOptions): Promise<Page<Project>>;
  /** Reads a project. */
  getProject(org: string, project: string, options?: ReadOptions): Promise<Project>;
  /** Creates a project. */
  createProject(org: string, body: ResourceCreate): Promise<Project>;
  /** Updates a project's name or description. */
  updateProject(org: string, project: string, body: ResourceUpdate): Promise<Project>;
  /** Archives a project. */
  archiveProject(org: string, project: string, version: number): Promise<Project>;
  /** Restores an archived project. */
  restoreProject(org: string, project: string, version: number): Promise<Project>;
  /** Lists one page of a project's environments. */
  listEnvironments(org: string, project: string, options?: ListOptions): Promise<Page<Environment>>;
  /** Creates an environment. */
  createEnvironment(org: string, project: string, body: ResourceCreate): Promise<Environment>;
  /** Updates an environment's name or description. */
  updateEnvironment(
    org: string,
    project: string,
    environment: string,
    body: ResourceUpdate,
  ): Promise<Environment>;
  /** Archives an environment. */
  archiveEnvironment(
    org: string,
    project: string,
    environment: string,
    version: number,
  ): Promise<Environment>;
  /** Restores an archived environment. */
  restoreEnvironment(
    org: string,
    project: string,
    environment: string,
    version: number,
  ): Promise<Environment>;
  /** Lists one page of a project's flags. */
  listFlags(org: string, project: string, options?: FlagListOptions): Promise<Page<Flag>>;
  /** Reads a flag. */
  getFlag(org: string, project: string, flag: string, options?: ReadOptions): Promise<Flag>;
  /** Creates a flag; it starts off in every environment. */
  createFlag(org: string, project: string, body: FlagCreate): Promise<Flag>;
  /** Updates a flag's name, description, client-side access or tags. */
  updateFlag(org: string, project: string, flag: string, body: FlagUpdate): Promise<Flag>;
  /** Archives a flag. */
  archiveFlag(org: string, project: string, flag: string, version: number): Promise<Flag>;
  /** Restores an archived flag. */
  restoreFlag(org: string, project: string, flag: string, version: number): Promise<Flag>;
  /** Reads a flag's on state and targeting in one environment. */
  getFlagEnvironment(
    org: string,
    project: string,
    flag: string,
    environment: string,
    options?: ReadOptions,
  ): Promise<FlagEnvironment>;
  /** Replaces a flag's on state and targeting in one environment. */
  putFlagEnvironment(
    org: string,
    project: string,
    flag: string,
    environment: string,
    body: FlagEnvironmentUpdate,
  ): Promise<FlagEnvironment>;
  /**
   * Mints a server or client SDK key for a live environment. The answer is the
   * only time the secret is ever shown, so it comes back apart from the key.
   */
  mintSdkKey(
    org: string,
    project: string,
    environment: string,
    body: SdkKeyCreate,
  ): Promise<MintedSdkKey>;
  /** Lists one page of an environment's SDK keys, revoked ones included, without secrets. */
  listSdkKeys(
    org: string,
    project: string,
    environment: string,
    options?: SdkKeyListOptions,
  ): Promise<Page<SdkKey>>;
  /** Revokes an SDK key at once; revoking a revoked key changes nothing. */
  revokeSdkKey(org: string, project: string, environment: string, keyId: string): Promise<SdkKey>;
  /** Evaluates one flag for one context in an environment, as a signed-in org member. */
  evaluate(
    org: string,
    project: string,
    environment: string,
    body: EvaluationRequest,
  ): Promise<Evaluation>;
  /** Deletes an org: shreds its key, marks it deleted and erases its data. Owners only. */
  deleteOrg(org: string): Promise<OrgDeletionReceipt>;
}

/**
 * Thrown when a response does not match its schema: the API and the console
 * disagree, and nothing from the response is trusted.
 */
export class ApiResponseShapeError extends Error {
  /** The request that answered with the unexpected body. */
  readonly path: string;

  /**
   * Builds the error.
   *
   * @param path - The request path.
   * @param issues - The schema's description of what did not match.
   */
  constructor(path: string, issues: string) {
    super(`The response from ${path} did not match the expected shape: ${issues}`);
    this.name = 'ApiResponseShapeError';
    this.path = path;
  }
}

/** The prefix every versioned management route, billing included, lives under. */
export const API_PREFIX = '/v1';

/** The org collection: `POST` creates an org. */
const ORGS_PATH = `${API_PREFIX}/orgs`;

/**
 * Encodes each segment and joins them under an org's management prefix.
 *
 * @param org - The org id.
 * @param segments - The path segments after the prefix.
 * @returns The request path.
 */
function orgPath(org: string, ...segments: string[]): string {
  return [ORGS_PATH, org, ...segments]
    .map((segment) => (segment.startsWith('/') ? segment : encodeURIComponent(segment)))
    .join('/');
}

/**
 * Builds the query string parameters of a list call.
 *
 * @param options - The paging options.
 * @returns The parameters, without the unset ones.
 */
function listQuery(options: FlagListOptions): QueryParams {
  const query: QueryParams = {};
  if (options.cursor !== undefined) {
    query['cursor'] = options.cursor;
  }
  if (options.limit !== undefined) {
    query['limit'] = options.limit;
  }
  if (options.includeArchived !== undefined) {
    query['include_archived'] = options.includeArchived;
  }
  if (options.archived !== undefined) {
    query['archived'] = options.archived;
  }
  return query;
}

/**
 * Parses a response body, refusing one that does not match.
 *
 * @param schema - The expected shape.
 * @param path - The request path, for the error.
 * @param body - The response body.
 * @returns The parsed body.
 * @throws {@link ApiResponseShapeError} When the body does not match.
 */
function parse<T extends z.ZodType>(schema: T, path: string, body: unknown): z.infer<T> {
  const result = schema.safeParse(body);
  if (!result.success) {
    throw new ApiResponseShapeError(path, result.error.message);
  }
  return result.data;
}

/**
 * Parses an org deletion receipt with the shared tenancy contract, reporting a
 * mismatch as the console's own shape error.
 *
 * @param path - The request path, for the error.
 * @param body - The response body.
 * @returns The receipt.
 * @throws {@link ApiResponseShapeError} When the body breaks the contract.
 */
function parseDeletionReceipt(path: string, body: unknown): OrgDeletionReceipt {
  try {
    return parseOrgDeletionReceipt(body);
  } catch (error) {
    if (error instanceof TenancyResponseError) {
      throw new ApiResponseShapeError(path, error.message);
    }
    throw error;
  }
}

/**
 * Builds the management API client over a configured {@link ApiClient}.
 *
 * @param client - The HTTP client, carrying the base URL and the token provider.
 * @returns The typed API.
 */
export function createFlagvaneApi(client: ApiClient): FlagvaneApi {
  const read = async <T extends z.ZodType>(
    schema: T,
    path: string,
    options: { query?: QueryParams; signal?: AbortSignal | undefined } = {},
  ): Promise<z.infer<T>> => {
    const request: { query?: QueryParams; signal?: AbortSignal } = {};
    if (options.query !== undefined) {
      request.query = options.query;
    }
    if (options.signal !== undefined) {
      request.signal = options.signal;
    }
    const response = await client.get(path, request);
    return parse(schema, path, response.data);
  };
  const write = async <T extends z.ZodType>(
    method: 'post' | 'patch' | 'put',
    schema: T,
    path: string,
    body: unknown,
  ): Promise<z.infer<T>> => {
    const response = await client[method](path, body);
    return parse(schema, path, response.data);
  };
  const list = <T extends z.ZodType>(schema: T, path: string, options: FlagListOptions = {}) =>
    read(schema, path, { query: listQuery(options), signal: options.signal });
  const sdkKeysPath = (org: string, project: string, environment: string, ...rest: string[]) =>
    orgPath(org, 'projects', project, 'environments', environment, 'sdk-keys', ...rest);

  return {
    http: client,
    createOrg: async (body) => {
      const response = await client.post(ORGS_PATH, body);
      return parseOrgSummary(response.data);
    },
    listProjects: (org, options) => list(projectPageSchema, orgPath(org, 'projects'), options),
    getProject: (org, project, options) =>
      read(projectSchema, orgPath(org, 'projects', project), { signal: options?.signal }),
    createProject: (org, body) => write('post', projectSchema, orgPath(org, 'projects'), body),
    updateProject: (org, project, body) =>
      write('patch', projectSchema, orgPath(org, 'projects', project), body),
    archiveProject: (org, project, version) =>
      write('post', projectSchema, orgPath(org, 'projects', project, 'archive'), { version }),
    restoreProject: (org, project, version) =>
      write('post', projectSchema, orgPath(org, 'projects', project, 'restore'), { version }),
    listEnvironments: (org, project, options) =>
      list(environmentPageSchema, orgPath(org, 'projects', project, 'environments'), options),
    createEnvironment: (org, project, body) =>
      write('post', environmentSchema, orgPath(org, 'projects', project, 'environments'), body),
    updateEnvironment: (org, project, environment, body) =>
      write(
        'patch',
        environmentSchema,
        orgPath(org, 'projects', project, 'environments', environment),
        body,
      ),
    archiveEnvironment: (org, project, environment, version) =>
      write(
        'post',
        environmentSchema,
        orgPath(org, 'projects', project, 'environments', environment, 'archive'),
        { version },
      ),
    restoreEnvironment: (org, project, environment, version) =>
      write(
        'post',
        environmentSchema,
        orgPath(org, 'projects', project, 'environments', environment, 'restore'),
        { version },
      ),
    listFlags: (org, project, options) =>
      list(flagPageSchema, orgPath(org, 'projects', project, 'flags'), options),
    getFlag: (org, project, flag, options) =>
      read(flagSchema, orgPath(org, 'projects', project, 'flags', flag), {
        signal: options?.signal,
      }),
    createFlag: (org, project, body) =>
      write('post', flagSchema, orgPath(org, 'projects', project, 'flags'), body),
    updateFlag: (org, project, flag, body) =>
      write('patch', flagSchema, orgPath(org, 'projects', project, 'flags', flag), body),
    archiveFlag: (org, project, flag, version) =>
      write('post', flagSchema, orgPath(org, 'projects', project, 'flags', flag, 'archive'), {
        version,
      }),
    restoreFlag: (org, project, flag, version) =>
      write('post', flagSchema, orgPath(org, 'projects', project, 'flags', flag, 'restore'), {
        version,
      }),
    getFlagEnvironment: (org, project, flag, environment, options) =>
      read(
        flagEnvironmentSchema,
        orgPath(org, 'projects', project, 'flags', flag, 'environments', environment),
        {
          signal: options?.signal,
        },
      ),
    putFlagEnvironment: (org, project, flag, environment, body) =>
      write(
        'put',
        flagEnvironmentSchema,
        orgPath(org, 'projects', project, 'flags', flag, 'environments', environment),
        body,
      ),
    mintSdkKey: (org, project, environment, body) =>
      write('post', mintedSdkKeySchema, sdkKeysPath(org, project, environment), body),
    listSdkKeys: (org, project, environment, options) =>
      list(sdkKeyPageSchema, sdkKeysPath(org, project, environment), options),
    revokeSdkKey: async (org, project, environment, keyId) => {
      const path = sdkKeysPath(org, project, environment, keyId, 'revoke');
      const response = await client.post(path);
      return parse(sdkKeySchema, path, response.data);
    },
    evaluate: (org, project, environment, body) =>
      write(
        'post',
        evaluationSchema,
        orgPath(org, 'projects', project, 'environments', environment, 'evaluate'),
        body,
      ),
    deleteOrg: async (org) => {
      const path = orgPath(org);
      const response = await client.delete(path);
      return parseDeletionReceipt(path, response.data);
    },
  };
}

/**
 * Adapts a list call to the shared paged list hooks: page one is read without
 * a cursor, each later page with the previous page's cursor, and the read is
 * aborted when the list is superseded.
 *
 * @param list - Reads one page with the given paging options.
 * @returns The page fetcher for `usePagedList` or `useAllPages`.
 */
export function pageFetcher<T>(list: (options: ListOptions) => Promise<Page<T>>): PageFetcher<T> {
  return async (cursor, { signal }) => {
    const page = await list(cursor === undefined ? { signal } : { cursor, signal });
    return { items: page.items, nextCursor: page.cursor };
  };
}

/**
 * Adapts a list call to `useInfiniteList`, paging as {@link pageFetcher} does.
 * The API does not count its lists, so the total is reported as unknown and a
 * count shows the rows read so far as a lower bound until the last page.
 *
 * @param list - Reads one page with the given paging options.
 * @returns The page fetcher for `useInfiniteList`.
 */
export function infinitePageFetcher<T>(
  list: (options: ListOptions) => Promise<Page<T>>,
): InfinitePageFetcher<T> {
  return async (cursor, { signal }) => {
    const page = await list(cursor === undefined ? { signal } : { cursor, signal });
    return {
      items: page.items,
      next_cursor: page.cursor,
      total: null,
      total_is_lower_bound: false,
    };
  };
}

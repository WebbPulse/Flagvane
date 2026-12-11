/**
 * The typed client of the Flagvane management API: the signed-in user's orgs,
 * and the projects, environments, flags, per-environment flag configuration
 * and billing under `/v1/orgs/{org}`.
 */

import type { ApiClient, QueryParams } from '@webbpulse/api-client';
import { parseBillingSummary, parseSessionUrl, type BillingSummary } from '@webbpulse/billing';
import { fetchMyOrgs, parseOrgSummary, type OrgSummary } from '@webbpulse/tenancy';
import type { z } from 'zod';

import {
  environmentPageSchema,
  environmentSchema,
  flagEnvironmentSchema,
  flagPageSchema,
  flagSchema,
  projectPageSchema,
  projectSchema,
  type Environment,
  type Flag,
  type FlagCreate,
  type FlagEnvironment,
  type FlagEnvironmentUpdate,
  type FlagUpdate,
  type OrgCreate,
  type Page,
  type Project,
  type ResourceCreate,
  type ResourceUpdate,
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

/** Options of a single read. */
export interface ReadOptions {
  /** Aborts the request. */
  signal?: AbortSignal;
}

/** Everything the console reads and writes through the management API. */
export interface FlagvaneApi {
  /** Lists the orgs the signed-in user belongs to, with their role in each. */
  listMyOrgs(options?: ReadOptions): Promise<OrgSummary[]>;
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
  listFlags(org: string, project: string, options?: ListOptions): Promise<Page<Flag>>;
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
  /** Reads an org's plan, subscription state and usage. */
  getBilling(org: string, options?: ReadOptions): Promise<BillingSummary>;
  /** Starts a Stripe Checkout for a plan and returns the URL to send the browser to. */
  createCheckoutSession(org: string, lookupKey: string): Promise<string>;
  /** Opens the Stripe customer portal and returns the URL to send the browser to. */
  createPortalSession(org: string): Promise<string>;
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

/** The org collection: `POST` creates an org. */
const ORGS_PATH = '/v1/orgs';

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
function listQuery(options: ListOptions): QueryParams {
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
    const response = await client.get<unknown>(path, request);
    return parse(schema, path, response.data);
  };
  const write = async <T extends z.ZodType>(
    method: 'post' | 'patch' | 'put',
    schema: T,
    path: string,
    body: unknown,
  ): Promise<z.infer<T>> => {
    const response = await client[method]<unknown>(path, body);
    return parse(schema, path, response.data);
  };
  const list = <T extends z.ZodType>(schema: T, path: string, options: ListOptions = {}) =>
    read(schema, path, { query: listQuery(options), signal: options.signal });

  return {
    listMyOrgs: (options) =>
      fetchMyOrgs(client, options?.signal === undefined ? {} : { signal: options.signal }),
    createOrg: async (body) => {
      const response = await client.post<unknown>(ORGS_PATH, body);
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
    getBilling: async (org, options) => {
      const path = orgPath(org, 'billing');
      const response = await client.get<unknown>(
        path,
        options?.signal === undefined ? {} : { signal: options.signal },
      );
      return parseBillingSummary(response.data);
    },
    createCheckoutSession: async (org, lookupKey) => {
      const response = await client.post<unknown>(orgPath(org, 'billing', 'checkout-session'), {
        lookup_key: lookupKey,
      });
      return parseSessionUrl(response.data);
    },
    createPortalSession: async (org) => {
      const response = await client.post<unknown>(orgPath(org, 'billing', 'portal-session'));
      return parseSessionUrl(response.data);
    },
  };
}

/**
 * Reads every page of a list call, following the cursor until it runs out.
 *
 * @param fetchPage - Reads one page from a cursor.
 * @param maxPages - The most pages to read, a guard against a cursor that never ends.
 * @returns The items of every page, in order.
 */
export async function listAll<T>(
  fetchPage: (cursor: string | undefined) => Promise<Page<T>>,
  maxPages = 50,
): Promise<T[]> {
  const items: T[] = [];
  let cursor: string | undefined;
  for (let page = 0; page < maxPages; page += 1) {
    const result = await fetchPage(cursor);
    items.push(...result.items);
    if (result.cursor === null) {
      break;
    }
    cursor = result.cursor;
  }
  return items;
}

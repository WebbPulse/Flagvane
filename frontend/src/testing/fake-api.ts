/**
 * An in-memory management API for component tests: it keeps the signed-in
 * user's orgs, projects, environments, flags, per-environment
 * configuration and billing, and enforces the version checks the real API does.
 * Its HTTP client serves the org list and billing routes the shared packages call.
 */

import { ApiError, createApiClient, type ApiClient } from '@webbpulse/api-client';
import type { BillingSummary, PlanView } from '@webbpulse/billing';
import { parseOrgId, type OrgRole, type OrgSummary } from '@webbpulse/tenancy';

import type { FlagvaneApi } from '../api/flagvane';
import type { Environment, Flag, FlagEnvironment, Page, Project, Targeting } from '../api/schemas';

/** The timestamp every fake record carries. */
const NOW = '2026-12-09T12:00:00Z';

/**
 * Builds a page holding every item.
 *
 * @param items - The items.
 * @returns The page.
 */
function page<T>(items: T[]): Page<T> {
  return { items, cursor: null };
}

/**
 * Builds the API error the real API answers for a missing resource.
 *
 * @param what - What was not found.
 * @returns The error.
 */
function notFound(what: string): ApiError {
  return new ApiError({
    status: 404,
    statusText: 'Not Found',
    body: { detail: `${what} not found.` },
    url: what,
    method: 'GET',
  });
}

/**
 * Builds the API error the real API answers for a stale version.
 *
 * @returns The error.
 */
function conflict(): ApiError {
  return new ApiError({
    status: 409,
    statusText: 'Conflict',
    body: { detail: 'The version is stale.' },
    url: 'fake',
    method: 'PUT',
  });
}

/**
 * Builds the API error the real API answers for an org slug already held.
 *
 * @returns The error.
 */
function slugTaken(): ApiError {
  return new ApiError({
    status: 409,
    statusText: 'Conflict',
    body: { detail: 'That slug is already taken.', error_code: 'slug_unavailable' },
    url: '/v1/orgs',
    method: 'POST',
  });
}

/**
 * Builds the API error the real API answers for a write to an org whose
 * subscription lapsed: the WebbPulse envelope carrying `billing_lapsed`.
 *
 * @returns The error.
 */
function billingLapsed(): ApiError {
  return new ApiError({
    status: 402,
    statusText: 'Payment Required',
    body: {
      success: false,
      status: 402,
      message:
        "The org's subscription has lapsed, so it is read-only. Update billing to make changes.",
      request_id: 'req-fake',
      error_code: 'billing_lapsed',
    },
    url: 'fake',
    method: 'POST',
  });
}

/** The origin the fake HTTP client answers on. */
const FAKE_HTTP_ORIGIN = 'https://api.flagvane.test';

/**
 * Builds a JSON response.
 *
 * @param body - The body to encode.
 * @param status - The HTTP status.
 * @returns The response.
 */
function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

/**
 * Builds the response the real API answers for a billing conflict.
 *
 * @param detail - Why the request conflicts.
 * @returns The response.
 */
function billingConflict(detail: string): Response {
  return jsonResponse({ detail, error_code: 'billing_conflict' }, 409);
}

/**
 * Encodes an org summary the way `GET /me/orgs` sends it.
 *
 * @param org - The org.
 * @returns The snake case body.
 */
function wireOrg(org: OrgSummary): Record<string, string> {
  return { org_id: org.orgId, slug: org.slug, name: org.name, status: org.status, role: org.role };
}

/**
 * Encodes a plan the way the billing routes send it.
 *
 * @param plan - The plan.
 * @returns The snake case body.
 */
function wirePlan(plan: PlanView): Record<string, unknown> {
  return {
    lookup_key: plan.lookupKey,
    name: plan.name,
    features: plan.features,
    limits: plan.limits,
    is_free: plan.isFree,
  };
}

/**
 * Encodes a billing summary the way `GET /v1/orgs/{org}/billing` sends it.
 *
 * @param summary - The summary.
 * @returns The snake case body.
 */
function wireBilling(summary: BillingSummary): Record<string, unknown> {
  return {
    state: summary.state,
    status: summary.status,
    plan: summary.plan === null ? null : wirePlan(summary.plan),
    quantity: summary.quantity,
    trial_end: summary.trialEnd,
    current_period_end: summary.currentPeriodEnd,
    grace_ends_at: summary.graceEndsAt,
    source: summary.source,
    usage: summary.usage.map((line) => ({
      meter: line.meter,
      used: line.used,
      included: line.included,
      period_end: line.periodEnd,
    })),
  };
}

/**
 * Resolves a fetch input to its URL.
 *
 * @param input - What fetch was called with.
 * @returns The URL.
 */
function urlOf(input: string | URL | Request): URL {
  if (input instanceof URL) {
    return input;
  }
  return new URL(typeof input === 'string' ? input : input.url);
}

/**
 * Reads the `lookup_key` of a Checkout request body.
 *
 * @param body - The request body.
 * @returns The lookup key, or null when the body has none.
 */
function lookupKeyOf(body: RequestInit['body']): string | null {
  if (typeof body !== 'string') {
    return null;
  }
  const parsed: unknown = JSON.parse(body);
  if (typeof parsed !== 'object' || parsed === null || !('lookup_key' in parsed)) {
    return null;
  }
  return typeof parsed.lookup_key === 'string' ? parsed.lookup_key : null;
}

/** The Free plan, as the API reports it. */
export const FREE_PLAN: PlanView = {
  lookupKey: 'flag_free_monthly',
  name: 'Free',
  features: [],
  limits: [{ meter: 'flag.evaluations', kind: 'hard', included: 1_000_000 }],
  isFree: true,
};

/** The Pro plan, as the API reports it. */
export const PRO_PLAN: PlanView = {
  lookupKey: 'flag_pro_monthly',
  name: 'Pro',
  features: [],
  limits: [{ meter: 'flag.evaluations', kind: 'overage', included: 10_000_000 }],
  isFree: false,
};

/**
 * Builds the billing summary of an org on a plan.
 *
 * @param plan - The plan.
 * @param change - Fields that differ from an entitled org with no subscription.
 * @returns The summary.
 */
export function fakeBilling(plan: PlanView, change: Partial<BillingSummary> = {}): BillingSummary {
  return {
    state: 'entitled',
    status: null,
    plan,
    quantity: 0,
    trialEnd: null,
    currentPeriodEnd: null,
    graceEndsAt: null,
    source: 'stripe',
    usage: [],
    ...change,
  };
}

/** The Checkout URL the fake answers with. */
export const FAKE_CHECKOUT_URL = 'https://checkout.stripe.test/session';

/** The portal URL the fake answers with. */
export const FAKE_PORTAL_URL = 'https://billing.stripe.test/session';

/** The org id component tests open, a well-formed ULID. */
export const FAKE_ORG_ID = '01JH0000000000000000000000';

/**
 * Builds an org summary as `GET /me/orgs` answers it.
 *
 * @param orgId - The org's ULID.
 * @param name - The org's display name.
 * @param role - The signed-in user's role in it.
 * @returns The summary.
 */
export function fakeOrg(orgId: string, name: string, role: OrgRole = 'owner'): OrgSummary {
  return {
    orgId: parseOrgId(orgId),
    slug: name.toLowerCase().replaceAll(' ', '-'),
    name,
    status: 'active',
    role,
  };
}

/** Targeting that serves the default on variation to everyone. */
export const DEFAULT_TARGETING: Targeting = {
  off_variation: null,
  fallthrough: { variation: 0, rollout: null },
  targets: [],
  rules: [],
  prerequisites: [],
};

/**
 * Builds a project record.
 *
 * @param key - The project key.
 * @param name - The project name.
 * @returns The project.
 */
export function fakeProject(key: string, name: string): Project {
  return {
    key,
    name,
    description: '',
    version: 1,
    archived: false,
    created_at: NOW,
    updated_at: NOW,
  };
}

/**
 * Builds an environment record.
 *
 * @param project - The project key.
 * @param key - The environment key.
 * @param name - The environment name.
 * @returns The environment.
 */
export function fakeEnvironment(project: string, key: string, name: string): Environment {
  return { ...fakeProject(key, name), project_key: project };
}

/**
 * Builds a boolean flag record.
 *
 * @param project - The project key.
 * @param key - The flag key.
 * @param name - The flag name.
 * @returns The flag.
 */
export function fakeFlag(project: string, key: string, name: string): Flag {
  return {
    ...fakeProject(key, name),
    project_key: project,
    kind: 'boolean',
    variations: [
      { value: true, name: 'On', description: '' },
      { value: false, name: 'Off', description: '' },
    ],
    defaults: { on_variation: 0, off_variation: 1 },
    client_side: false,
    tags: [],
    salt: `salt-${key}`,
  };
}

/** The in-memory API; one org, any number of projects. */
export class FakeFlagvaneApi implements FlagvaneApi {
  /** The signed-in user's orgs, in the order the API lists them. */
  readonly orgs: OrgSummary[] = [];
  /** Projects by key. */
  readonly projects = new Map<string, Project>();
  /** Environments by `project/environment`. */
  readonly environments = new Map<string, Environment>();
  /** Flags by `project/flag`. */
  readonly flags = new Map<string, Flag>();
  /** Saved configurations by `project/flag/environment`. */
  readonly configs = new Map<string, FlagEnvironment>();
  /** The org's billing. */
  billing: BillingSummary = fakeBilling(FREE_PLAN);
  /** Whether the org has a Stripe customer the portal can open. */
  hasCustomer = false;
  /** The plans Checkout was started for, in order. */
  readonly checkouts: string[] = [];
  /** How many times the portal was opened. */
  portalSessions = 0;
  /** Whether `GET /me/orgs` never answers, to hold pages in their loading state. */
  orgListPending = false;
  /** Whether the org's subscription lapsed, so flag writes answer 402 `billing_lapsed`. */
  lapsed = false;
  /** The HTTP client, answering the org list and billing routes from this fake. */
  readonly http: ApiClient = createApiClient({
    baseUrl: FAKE_HTTP_ORIGIN,
    fetch: (input, init) => {
      const url = urlOf(input);
      if (this.orgListPending && url.pathname === '/me/orgs') {
        return new Promise<never>(() => undefined);
      }
      return Promise.resolve(this.serve(url, init));
    },
    retries: 0,
  });

  /**
   * Answers one HTTP request the shared org and billing packages make.
   *
   * @param url - The request URL.
   * @param init - The request options.
   * @returns The response.
   */
  private serve(url: URL, init: RequestInit | undefined): Response {
    const method = init?.method ?? 'GET';
    const billingPrefix = `/v1/orgs/${FAKE_ORG_ID}/billing`;
    if (method === 'GET' && url.pathname === '/me/orgs') {
      return jsonResponse(this.orgs.map(wireOrg));
    }
    if (method === 'GET' && url.pathname === billingPrefix) {
      return jsonResponse(wireBilling(this.billing));
    }
    if (method === 'POST' && url.pathname === `${billingPrefix}/checkout-session`) {
      const lookupKey = lookupKeyOf(init?.body);
      if (lookupKey === null) {
        return jsonResponse({ detail: 'lookup_key is required.' }, 422);
      }
      if (this.billing.status !== null) {
        return billingConflict('The org already has a subscription.');
      }
      this.checkouts.push(lookupKey);
      return jsonResponse({ url: FAKE_CHECKOUT_URL });
    }
    if (method === 'POST' && url.pathname === `${billingPrefix}/portal-session`) {
      if (!this.hasCustomer) {
        return billingConflict('The org has no billing account yet.');
      }
      this.portalSessions += 1;
      return jsonResponse({ url: FAKE_PORTAL_URL });
    }
    return jsonResponse({ detail: 'Not found.' }, 404);
  }

  /**
   * Adds a project with its environments and flags.
   *
   * @param project - The project.
   * @param environments - Its environments.
   * @param flags - Its flags.
   * @returns This API, for chaining.
   */
  seed(project: Project, environments: Environment[], flags: Flag[]): this {
    this.projects.set(project.key, project);
    for (const environment of environments) {
      this.environments.set(`${project.key}/${environment.key}`, environment);
    }
    for (const flag of flags) {
      this.flags.set(`${project.key}/${flag.key}`, flag);
    }
    return this;
  }

  /**
   * Lists the live items, or all of them when asked.
   *
   * @param items - The candidates.
   * @param includeArchived - Whether archived ones are kept.
   * @returns The page.
   */
  private visible<T extends { archived: boolean }>(
    items: T[],
    includeArchived: boolean | undefined,
  ): Page<T> {
    return page(items.filter((item) => includeArchived === true || !item.archived));
  }

  /**
   * Reads a stored record or rejects as the API would.
   *
   * @param map - Where it is stored.
   * @param key - Its storage key.
   * @returns The record.
   */
  private found<T>(map: Map<string, T>, key: string): T {
    const value = map.get(key);
    if (value === undefined) {
      throw notFound(key);
    }
    return value;
  }

  /**
   * Replaces a versioned record after checking the caller's version.
   *
   * @param map - Where it is stored.
   * @param key - Its storage key.
   * @param version - The version the caller read.
   * @param change - The fields to change.
   * @returns The stored record.
   */
  private bump<T extends { version: number }>(
    map: Map<string, T>,
    key: string,
    version: number,
    change: Partial<T>,
  ): T {
    const current = this.found(map, key);
    if (current.version !== version) {
      throw conflict();
    }
    const next: T = { ...current, ...change, version: current.version + 1 };
    map.set(key, next);
    return next;
  }

  /**
   * Adds orgs the signed-in user belongs to.
   *
   * @param orgs - The orgs, in listing order.
   * @returns This API, for chaining.
   */
  seedOrgs(...orgs: OrgSummary[]): this {
    this.orgs.push(...orgs);
    return this;
  }

  /** {@inheritDoc FlagvaneApi.createOrg} */
  createOrg: FlagvaneApi['createOrg'] = ({ name, slug }) => {
    if (this.orgs.some((org) => org.slug === slug)) {
      return Promise.reject(slugTaken());
    }
    const created: OrgSummary = {
      orgId: parseOrgId(`01JK${String(this.orgs.length + 1).padStart(22, '0')}`),
      slug,
      name,
      status: 'pending',
      role: 'owner',
    };
    this.orgs.push(created);
    return Promise.resolve(created);
  };

  /** {@inheritDoc FlagvaneApi.listProjects} */
  listProjects: FlagvaneApi['listProjects'] = (_org, options) =>
    Promise.resolve(this.visible([...this.projects.values()], options?.includeArchived));

  /** {@inheritDoc FlagvaneApi.getProject} */
  getProject: FlagvaneApi['getProject'] = (_org, project) =>
    Promise.resolve(this.found(this.projects, project));

  /** {@inheritDoc FlagvaneApi.createProject} */
  createProject: FlagvaneApi['createProject'] = (_org, body) => {
    const project = { ...fakeProject(body.key, body.name), description: body.description };
    this.projects.set(project.key, project);
    return Promise.resolve(project);
  };

  /** {@inheritDoc FlagvaneApi.updateProject} */
  updateProject: FlagvaneApi['updateProject'] = (_org, project, { version, ...change }) =>
    Promise.resolve(this.bump(this.projects, project, version, change));

  /** {@inheritDoc FlagvaneApi.archiveProject} */
  archiveProject: FlagvaneApi['archiveProject'] = (_org, project, version) =>
    Promise.resolve(this.bump(this.projects, project, version, { archived: true }));

  /** {@inheritDoc FlagvaneApi.restoreProject} */
  restoreProject: FlagvaneApi['restoreProject'] = (_org, project, version) =>
    Promise.resolve(this.bump(this.projects, project, version, { archived: false }));

  /** {@inheritDoc FlagvaneApi.listEnvironments} */
  listEnvironments: FlagvaneApi['listEnvironments'] = (_org, project, options) =>
    Promise.resolve(
      this.visible(
        [...this.environments.values()].filter(
          (environment) => environment.project_key === project,
        ),
        options?.includeArchived,
      ),
    );

  /** {@inheritDoc FlagvaneApi.createEnvironment} */
  createEnvironment: FlagvaneApi['createEnvironment'] = (_org, project, body) => {
    const environment = {
      ...fakeEnvironment(project, body.key, body.name),
      description: body.description,
    };
    this.environments.set(`${project}/${body.key}`, environment);
    return Promise.resolve(environment);
  };

  /** {@inheritDoc FlagvaneApi.updateEnvironment} */
  updateEnvironment: FlagvaneApi['updateEnvironment'] = (
    _org,
    project,
    environment,
    { version, ...change },
  ) => Promise.resolve(this.bump(this.environments, `${project}/${environment}`, version, change));

  /** {@inheritDoc FlagvaneApi.archiveEnvironment} */
  archiveEnvironment: FlagvaneApi['archiveEnvironment'] = (_org, project, environment, version) =>
    Promise.resolve(
      this.bump(this.environments, `${project}/${environment}`, version, { archived: true }),
    );

  /** {@inheritDoc FlagvaneApi.restoreEnvironment} */
  restoreEnvironment: FlagvaneApi['restoreEnvironment'] = (_org, project, environment, version) =>
    Promise.resolve(
      this.bump(this.environments, `${project}/${environment}`, version, { archived: false }),
    );

  /** {@inheritDoc FlagvaneApi.listFlags} */
  listFlags: FlagvaneApi['listFlags'] = (_org, project, options) =>
    Promise.resolve(
      this.visible(
        [...this.flags.values()].filter((flag) => flag.project_key === project),
        options?.includeArchived,
      ),
    );

  /** {@inheritDoc FlagvaneApi.getFlag} */
  getFlag: FlagvaneApi['getFlag'] = (_org, project, flag) =>
    Promise.resolve(this.found(this.flags, `${project}/${flag}`));

  /** {@inheritDoc FlagvaneApi.createFlag} */
  createFlag: FlagvaneApi['createFlag'] = (_org, project, body) => {
    if (this.lapsed) {
      return Promise.reject(billingLapsed());
    }
    const flag: Flag = { ...fakeFlag(project, body.key, body.name), ...body };
    this.flags.set(`${project}/${body.key}`, flag);
    return Promise.resolve(flag);
  };

  /** {@inheritDoc FlagvaneApi.updateFlag} */
  updateFlag: FlagvaneApi['updateFlag'] = (_org, project, flag, { version, ...change }) => {
    const fields: Partial<Flag> = {};
    if (change.name !== undefined) fields.name = change.name;
    if (change.description !== undefined) fields.description = change.description;
    if (change.client_side !== undefined) fields.client_side = change.client_side;
    if (change.tags !== undefined) fields.tags = change.tags;
    return Promise.resolve(this.bump(this.flags, `${project}/${flag}`, version, fields));
  };

  /** {@inheritDoc FlagvaneApi.archiveFlag} */
  archiveFlag: FlagvaneApi['archiveFlag'] = (_org, project, flag, version) =>
    Promise.resolve(this.bump(this.flags, `${project}/${flag}`, version, { archived: true }));

  /** {@inheritDoc FlagvaneApi.restoreFlag} */
  restoreFlag: FlagvaneApi['restoreFlag'] = (_org, project, flag, version) =>
    Promise.resolve(this.bump(this.flags, `${project}/${flag}`, version, { archived: false }));

  /** {@inheritDoc FlagvaneApi.getFlagEnvironment} */
  getFlagEnvironment: FlagvaneApi['getFlagEnvironment'] = (_org, project, flag, environment) => {
    this.found(this.flags, `${project}/${flag}`);
    const saved = this.configs.get(`${project}/${flag}/${environment}`);
    return Promise.resolve(
      saved ?? {
        project_key: project,
        environment_key: environment,
        flag_key: flag,
        on: false,
        targeting: DEFAULT_TARGETING,
        version: 0,
        updated_at: null,
      },
    );
  };

  /** {@inheritDoc FlagvaneApi.putFlagEnvironment} */
  putFlagEnvironment: FlagvaneApi['putFlagEnvironment'] = async (
    org,
    project,
    flag,
    environment,
    body,
  ) => {
    if (this.lapsed) {
      throw billingLapsed();
    }
    const current = await this.getFlagEnvironment(org, project, flag, environment);
    if (current.version !== body.version) {
      throw conflict();
    }
    const next: FlagEnvironment = {
      ...current,
      on: body.on,
      targeting: body.targeting,
      version: current.version + 1,
      updated_at: NOW,
    };
    this.configs.set(`${project}/${flag}/${environment}`, next);
    return next;
  };
}

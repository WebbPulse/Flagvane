/**
 * An in-memory management API for component tests: it keeps the signed-in
 * user's orgs, projects, environments, flags, per-environment
 * configuration, SDK keys and billing, and enforces the version checks the real
 * API does.
 * Its HTTP client serves the org list and billing routes the shared packages call.
 */

import { ApiError, createApiClient, type ApiClient } from '@webbpulse/api-client';
import type { BillingSummary, PlanView } from '@webbpulse/billing';
import {
  isOrgRole,
  parseOrgId,
  type OrgDeletionReceipt,
  type OrgRole,
  type OrgSummary,
} from '@webbpulse/tenancy';

import type { FlagvaneApi, ListOptions } from '../api/flagvane';
import type { PendingInvite } from '../api/invites';
import type { OrgMember } from '../api/members';
import type {
  Environment,
  Evaluation,
  Flag,
  FlagEnvironment,
  MintedSdkKey,
  Page,
  Project,
  SdkKey,
  SdkKeyKind,
  Targeting,
} from '../api/schemas';
import { FAKE_USER_ID } from './fake-auth';

/** The timestamp every fake record carries. */
const NOW = '2026-12-09T12:00:00Z';

/**
 * Builds one page of items: `size` items from the offset the cursor names, with
 * the next page's cursor, or every item when no size is set.
 *
 * @param items - The items.
 * @param size - The most items on a page, or undefined for one page of all.
 * @param cursor - The previous page's cursor; undefined for page one.
 * @returns The page.
 */
function page<T>(items: T[], size: number | undefined, cursor: string | undefined): Page<T> {
  if (size === undefined) {
    return { items, cursor: null };
  }
  const start = cursor === undefined ? 0 : Number(cursor);
  const end = start + size;
  return { items: items.slice(start, end), cursor: end < items.length ? String(end) : null };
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
    body: {
      success: false,
      status: 409,
      message: 'The resource changed since it was read; re-read it and retry.',
      request_id: 'req-fake',
      error_code: 'version_conflict',
    },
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
 * Builds the API error the real API answers for a key already held, by an
 * archived record too.
 *
 * @returns The error.
 */
function keyTaken(): ApiError {
  return new ApiError({
    status: 409,
    statusText: 'Conflict',
    body: {
      success: false,
      status: 409,
      message: 'A resource with that key already exists.',
      request_id: 'req-fake',
      error_code: 'already_exists',
    },
    url: 'fake',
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

/**
 * Runs a synchronous fake call as the real client would answer it: a thrown
 * error becomes a rejection.
 *
 * @param run - The call.
 * @returns Its result, or a rejection with what it threw.
 */
function answer<T>(run: () => T): Promise<T> {
  try {
    return Promise.resolve(run());
  } catch (error) {
    return Promise.reject(error instanceof Error ? error : new Error(String(error)));
  }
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

/**
 * Reads the role of a member role change's body.
 *
 * @param body - The request body.
 * @returns The role, or null when the body has none.
 */
function roleOf(body: RequestInit['body']): OrgRole | null {
  if (typeof body !== 'string') {
    return null;
  }
  const parsed: unknown = JSON.parse(body);
  if (typeof parsed !== 'object' || parsed === null || !('role' in parsed)) {
    return null;
  }
  return isOrgRole(parsed.role) ? parsed.role : null;
}

/** The message the API refuses to leave an org without an owner with. */
export const LAST_OWNER_MESSAGE = 'An org must keep at least one owner; transfer ownership first.';

/**
 * Builds a member record.
 *
 * @param userId - The member's user id.
 * @param role - Their role.
 * @returns The member.
 */
export function fakeMember(userId: string, role: OrgRole): OrgMember {
  return { user_id: userId, role, created_at: NOW };
}

/** The address of {@link fakeInvite}'s invitee, unless another is given. */
export const FAKE_INVITEE = 'grace@example.com';

/**
 * Builds a pending invite record.
 *
 * @param inviteId - The invite's id.
 * @param role - The role accepting grants.
 * @param change - Fields that differ from a live invite to {@link FAKE_INVITEE}.
 * @returns The invite.
 */
export function fakeInvite(
  inviteId: string,
  role: OrgRole = 'member',
  change: Partial<PendingInvite> = {},
): PendingInvite {
  return {
    invite_id: inviteId,
    email: FAKE_INVITEE,
    role,
    invited_by: FAKE_USER_ID,
    created_at: NOW,
    expires_at: '2027-01-08T12:00:00Z',
    expired: false,
    ...change,
  };
}

/** How the fake refuses an invite request: the status and the `error_code`. */
export interface FakeRefusal {
  /** The HTTP status. */
  status: number;
  /** The envelope's `error_code`. */
  code: string;
}

/**
 * Reads one string field of a JSON request body.
 *
 * @param body - The request body.
 * @param field - The field's name.
 * @returns The value, or null when it is missing or not a string.
 */
function stringField(body: RequestInit['body'], field: string): string | null {
  if (typeof body !== 'string') {
    return null;
  }
  const parsed: unknown = JSON.parse(body);
  if (typeof parsed !== 'object' || parsed === null) {
    return null;
  }
  const value: unknown = Reflect.get(parsed, field);
  return typeof value === 'string' ? value : null;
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

/** The placeholder secret the fake mints for a server key; never a real key. */
export const FAKE_SERVER_SDK_SECRET = 'fv_srv_EXAMPLE';

/** The placeholder secret the fake mints for a client key; never a real key. */
export const FAKE_CLIENT_SDK_SECRET = 'fv_cli_EXAMPLE';

/** The placeholder secret of each kind of key. */
const FAKE_SDK_SECRETS: Record<SdkKeyKind, string> = {
  server: FAKE_SERVER_SDK_SECRET,
  client: FAKE_CLIENT_SDK_SECRET,
};

/**
 * Builds an SDK key record as the list route answers it, without a secret.
 *
 * @param project - The project key.
 * @param environment - The environment key.
 * @param id - The key's 32 hex digit id.
 * @param kind - Whether it is a server or a client key.
 * @param name - Its label.
 * @returns The SDK key.
 */
export function fakeSdkKey(
  project: string,
  environment: string,
  id: string,
  kind: SdkKeyKind = 'server',
  name = 'Backend',
): SdkKey {
  return {
    id,
    kind,
    name,
    prefix: FAKE_SDK_SECRETS[kind].slice(0, 7),
    project_key: project,
    environment_key: environment,
    created_at: NOW,
    created_by: 'user-1',
    revoked_at: null,
  };
}

/** The deletion receipt times the fake answers with. */
const FAKE_UNRECOVERABLE_BY = '2027-01-08T12:00:00Z';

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

/**
 * Builds the response the real API refuses an invite request with.
 *
 * @param refusal - The status and the `error_code`.
 * @returns The response, in the WebbPulse envelope.
 */
function refusedInvite({ status, code }: FakeRefusal): Response {
  return jsonResponse(
    {
      success: false,
      status,
      message: `The API refused with ${code}.`,
      request_id: 'req-fake',
      error_code: code,
    },
    status,
  );
}

/** The in-memory API; one org, any number of projects. */
export class FakeFlagvaneApi implements FlagvaneApi {
  /** The signed-in user's orgs, in the order the API lists them. */
  readonly orgs: OrgSummary[] = [];
  /** The org's members, oldest first; {@link FAKE_USER_ID} is the signed-in user. */
  readonly members: OrgMember[] = [];
  /** The status every member route fails with, or undefined to answer normally. */
  memberFailure: number | undefined = undefined;
  /** The org's pending invites, oldest first. */
  readonly invites: PendingInvite[] = [];
  /** How every invite request is refused, or undefined to answer normally. */
  inviteRefusal: FakeRefusal | undefined = undefined;
  /** Whether the mail provider takes an invite's message. */
  inviteMailSent = true;
  /** The ids of the invites resent, in order. */
  readonly resentInvites: string[] = [];
  /** The tokens sent to the accept route, in order. */
  readonly acceptedTokens: string[] = [];
  /** The org accepting an invite joins. */
  invitedOrg: OrgSummary | undefined = undefined;
  /** The URL of every HTTP request the fake answered, in order. */
  readonly requestedUrls: string[] = [];
  /** Projects by key. */
  readonly projects = new Map<string, Project>();
  /** Environments by `project/environment`. */
  readonly environments = new Map<string, Environment>();
  /** Flags by `project/flag`. */
  readonly flags = new Map<string, Flag>();
  /** Saved configurations by `project/flag/environment`. */
  readonly configs = new Map<string, FlagEnvironment>();
  /** The most items a list call returns per page, or undefined for one page of all. */
  pageSize: number | undefined = undefined;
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
  /** Whether the org's subscription lapsed, so project and flag writes answer 402 `billing_lapsed`. */
  lapsed = false;
  /** SDK keys by `project/environment/id`, in minting order, never with a secret. */
  readonly sdkKeys = new Map<string, SdkKey>();
  /** The orgs deleted, in order. */
  readonly deletedOrgs: string[] = [];
  /** The answer `evaluate` gives, or undefined to serve the flag's default on variation. */
  evaluation: Evaluation | undefined = undefined;
  /** The HTTP client, answering the org list and billing routes from this fake. */
  readonly http: ApiClient = createApiClient({
    baseUrl: FAKE_HTTP_ORIGIN,
    fetch: (input, init) => {
      const url = urlOf(input);
      this.requestedUrls.push(url.href);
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
    if (method === 'POST' && url.pathname === '/me/invites/accept') {
      return this.acceptInvite(init?.body);
    }
    const invitesPrefix = `/v1/orgs/${FAKE_ORG_ID}/invites`;
    if (url.pathname === invitesPrefix || url.pathname.startsWith(`${invitesPrefix}/`)) {
      return this.serveInvites(method, url.pathname.slice(invitesPrefix.length + 1), init?.body);
    }
    const membersPrefix = `/v1/orgs/${FAKE_ORG_ID}/members`;
    if (url.pathname === membersPrefix || url.pathname.startsWith(`${membersPrefix}/`)) {
      const userId = decodeURIComponent(url.pathname.slice(membersPrefix.length + 1));
      return this.serveMembers(method, userId, init?.body);
    }
    if (method === 'DELETE' && url.pathname === `/v1/orgs/${FAKE_ORG_ID}/membership`) {
      const left = this.replaceMember(FAKE_USER_ID, null);
      if (left.ok) {
        this.orgs.splice(
          this.orgs.findIndex(({ orgId }) => orgId === FAKE_ORG_ID),
          1,
        );
      }
      return left;
    }
    return jsonResponse({ detail: 'Not found.' }, 404);
  }

  /**
   * Answers one acceptance: the refusal when one is set, else the invited org,
   * which the signed-in user then belongs to.
   *
   * @param body - The request body.
   * @returns The response.
   */
  private acceptInvite(body: RequestInit['body']): Response {
    const token = stringField(body, 'token');
    if (token === null) {
      return jsonResponse({ detail: 'token is required.' }, 422);
    }
    this.acceptedTokens.push(token);
    if (this.inviteRefusal !== undefined) {
      return refusedInvite(this.inviteRefusal);
    }
    if (this.invitedOrg === undefined) {
      return refusedInvite({ status: 404, code: 'invite_not_found' });
    }
    this.orgs.push(this.invitedOrg);
    return jsonResponse(wireOrg(this.invitedOrg));
  }

  /**
   * Answers one request to the org's invite routes.
   *
   * @param method - The HTTP method.
   * @param rest - The path after the collection: empty, or `id/action`.
   * @param body - The request body.
   * @returns The response.
   */
  private serveInvites(method: string, rest: string, body: RequestInit['body']): Response {
    if (this.inviteRefusal !== undefined) {
      return refusedInvite(this.inviteRefusal);
    }
    if (method === 'GET') {
      return jsonResponse(this.invites);
    }
    if (rest === '') {
      const email = stringField(body, 'email');
      const role = roleOf(body);
      if (email === null || role === null) {
        return jsonResponse({ detail: 'email and role are required.' }, 422);
      }
      const invite = fakeInvite(`invite-${String(this.invites.length + 1)}`, role, { email });
      this.invites.push(invite);
      return jsonResponse({ ...invite, email_sent: this.inviteMailSent }, 201);
    }
    const [inviteId, action] = rest.split('/');
    const index = this.invites.findIndex(({ invite_id }) => invite_id === inviteId);
    const current = this.invites[index];
    if (current === undefined) {
      return refusedInvite({ status: 404, code: 'invite_not_found' });
    }
    if (action === 'revoke') {
      this.invites.splice(index, 1);
      return new Response(null, { status: 204 });
    }
    this.resentInvites.push(current.invite_id);
    const renewed = { ...current, expired: false };
    this.invites[index] = renewed;
    return jsonResponse({ ...renewed, email_sent: this.inviteMailSent });
  }

  /**
   * Answers one request to the member routes, by the API's rules: only owners
   * and admins manage members, and only an owner may touch or make an owner.
   *
   * @param method - The HTTP method.
   * @param userId - The member the path names, or empty for the collection.
   * @param body - The request body.
   * @returns The response.
   */
  private serveMembers(method: string, userId: string, body: RequestInit['body']): Response {
    if (this.memberFailure !== undefined) {
      return jsonResponse({ detail: 'The members are unavailable.' }, this.memberFailure);
    }
    if (method === 'GET') {
      return jsonResponse(this.members);
    }
    const target = this.members.find((member) => member.user_id === userId);
    if (target === undefined) {
      return jsonResponse({ detail: 'No such member in this org.', error_code: 'not_found' }, 404);
    }
    const role = method === 'PATCH' ? roleOf(body) : null;
    if (method === 'PATCH' && role === null) {
      return jsonResponse({ detail: 'role is required.' }, 422);
    }
    const caller = this.members.find((member) => member.user_id === FAKE_USER_ID)?.role;
    const touchesOwner = target.role === 'owner' || role === 'owner';
    if (caller !== 'owner' && (caller !== 'admin' || touchesOwner)) {
      return jsonResponse({ detail: 'Forbidden.', error_code: 'forbidden' }, 403);
    }
    return this.replaceMember(userId, role);
  }

  /**
   * Changes a member's role or removes them, refusing to leave no owner.
   *
   * @param userId - The member's user id.
   * @param role - The new role, or null to remove them.
   * @returns The changed member, a 204 for a removal, or the refusal.
   */
  private replaceMember(userId: string, role: OrgRole | null): Response {
    const index = this.members.findIndex((member) => member.user_id === userId);
    const current = this.members[index];
    if (current === undefined) {
      return jsonResponse({ detail: 'No such member in this org.', error_code: 'not_found' }, 404);
    }
    const owners = this.members.filter((member) => member.role === 'owner').length;
    if (current.role === 'owner' && role !== 'owner' && owners === 1) {
      return jsonResponse({ detail: LAST_OWNER_MESSAGE, error_code: 'last_owner' }, 409);
    }
    if (role === null) {
      this.members.splice(index, 1);
      return new Response(null, { status: 204 });
    }
    const changed: OrgMember = { ...current, role };
    this.members[index] = changed;
    this.orgs.forEach((summary, position) => {
      if (userId === FAKE_USER_ID && summary.orgId === FAKE_ORG_ID) {
        this.orgs[position] = { ...summary, role };
      }
    });
    return jsonResponse(changed);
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
   * Lists one page of the live items, or of all of them when asked.
   *
   * @param items - The candidates.
   * @param options - The list call's paging options.
   * @returns The page.
   */
  private visible<T extends { archived: boolean }>(
    items: T[],
    options: ListOptions | undefined,
  ): Page<T> {
    return page(
      items.filter((item) => options?.includeArchived === true || !item.archived),
      this.pageSize,
      options?.cursor,
    );
  }

  /**
   * Reads a stored record or rejects as the API would.
   *
   * @param map - Where it is stored.
   * @param key - Its storage key.
   * @returns The record.
   * @throws ApiError A 404 when nothing is stored under the key.
   */
  private found<T>(map: Map<string, T>, key: string): T {
    const value = map.get(key);
    if (value === undefined) {
      throw notFound(key);
    }
    return value;
  }

  /**
   * Refuses a write while the org's subscription is lapsed.
   *
   * @throws ApiError A 402 when {@link FakeFlagvaneApi.lapsed} is set.
   */
  private checkWritable(): void {
    if (this.lapsed) {
      throw billingLapsed();
    }
  }

  /**
   * Replaces a versioned record after checking the caller's version.
   *
   * @param map - Where it is stored.
   * @param key - Its storage key.
   * @param version - The version the caller read.
   * @param change - The fields to change.
   * @returns The stored record.
   * @throws ApiError A 404 when nothing is stored, or a 409 when the version is stale.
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

  /**
   * Adds members to the org the fake serves.
   *
   * @param members - The members, oldest first.
   * @returns This API, for chaining.
   */
  seedMembers(...members: OrgMember[]): this {
    this.members.push(...members);
    return this;
  }

  /**
   * Creates an org the signed-in user owns, refusing a slug already held.
   *
   * @returns The new org.
   */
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

  /**
   * Lists one page of the projects.
   *
   * @param _org - The org id; the fake holds one org.
   * @param options - The paging options.
   * @returns The page.
   */
  listProjects: FlagvaneApi['listProjects'] = (_org, options) =>
    Promise.resolve(this.visible([...this.projects.values()], options));

  /**
   * Reads one project.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @returns The project.
   */
  getProject: FlagvaneApi['getProject'] = (_org, project) =>
    answer(() => this.found(this.projects, project));

  /**
   * Stores a new project, refusing a key already held.
   *
   * @param _org - The org id; the fake holds one org.
   * @param body - The new record's fields.
   * @returns The project.
   */
  createProject: FlagvaneApi['createProject'] = (_org, body) =>
    answer(() => {
      this.checkWritable();
      if (this.projects.has(body.key)) {
        throw keyTaken();
      }
      const project = { ...fakeProject(body.key, body.name), description: body.description };
      this.projects.set(project.key, project);
      return project;
    });

  /**
   * Changes a project after checking its version.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @returns The changed project.
   */
  updateProject: FlagvaneApi['updateProject'] = (_org, project, { version, ...change }) =>
    answer(() => {
      this.checkWritable();
      return this.bump(this.projects, project, version, change);
    });

  /**
   * Archives a project after checking its version.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param version - The version the caller read.
   * @returns The archived project.
   */
  archiveProject: FlagvaneApi['archiveProject'] = (_org, project, version) =>
    answer(() => {
      this.checkWritable();
      return this.bump(this.projects, project, version, { archived: true });
    });

  /**
   * Restores an archived project after checking its version.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param version - The version the caller read.
   * @returns The restored project.
   */
  restoreProject: FlagvaneApi['restoreProject'] = (_org, project, version) =>
    answer(() => {
      this.checkWritable();
      return this.bump(this.projects, project, version, { archived: false });
    });

  /**
   * Lists one page of a project's environments.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param options - The paging options.
   * @returns The page.
   */
  listEnvironments: FlagvaneApi['listEnvironments'] = (_org, project, options) =>
    Promise.resolve(
      this.visible(
        [...this.environments.values()].filter(
          (environment) => environment.project_key === project,
        ),
        options,
      ),
    );

  /**
   * Stores a new environment.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param body - The new record's fields.
   * @returns The environment.
   */
  createEnvironment: FlagvaneApi['createEnvironment'] = (_org, project, body) =>
    answer(() => {
      this.checkWritable();
      if (this.environments.has(`${project}/${body.key}`)) {
        throw keyTaken();
      }
      const environment = {
        ...fakeEnvironment(project, body.key, body.name),
        description: body.description,
      };
      this.environments.set(`${project}/${body.key}`, environment);
      return environment;
    });

  /**
   * Changes an environment after checking its version.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param environment - The environment key.
   * @returns The changed environment.
   */
  updateEnvironment: FlagvaneApi['updateEnvironment'] = (
    _org,
    project,
    environment,
    { version, ...change },
  ) =>
    answer(() => {
      this.checkWritable();
      return this.bump(this.environments, `${project}/${environment}`, version, change);
    });

  /**
   * Archives an environment after checking its version.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param environment - The environment key.
   * @param version - The version the caller read.
   * @returns The archived environment.
   */
  archiveEnvironment: FlagvaneApi['archiveEnvironment'] = (_org, project, environment, version) =>
    answer(() => {
      this.checkWritable();
      return this.bump(this.environments, `${project}/${environment}`, version, { archived: true });
    });

  /**
   * Restores an archived environment after checking its version.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param environment - The environment key.
   * @param version - The version the caller read.
   * @returns The restored environment.
   */
  restoreEnvironment: FlagvaneApi['restoreEnvironment'] = (_org, project, environment, version) =>
    answer(() => {
      this.checkWritable();
      return this.bump(this.environments, `${project}/${environment}`, version, {
        archived: false,
      });
    });

  /**
   * Lists one page of a project's flags.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param options - The paging options.
   * @returns The page.
   */
  listFlags: FlagvaneApi['listFlags'] = (_org, project, options) =>
    Promise.resolve(
      this.visible(
        [...this.flags.values()].filter(
          (flag) =>
            flag.project_key === project && (options?.archived === undefined || flag.archived),
        ),
        options?.archived === undefined ? options : { ...options, includeArchived: true },
      ),
    );

  /**
   * Reads one flag.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param flag - The flag key.
   * @returns The flag.
   */
  getFlag: FlagvaneApi['getFlag'] = (_org, project, flag) =>
    Promise.resolve(this.found(this.flags, `${project}/${flag}`));

  /**
   * Stores a new flag.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param body - The new record's fields.
   * @returns The flag.
   */
  createFlag: FlagvaneApi['createFlag'] = (_org, project, body) => {
    if (this.lapsed) {
      return Promise.reject(billingLapsed());
    }
    const flag: Flag = { ...fakeFlag(project, body.key, body.name), ...body };
    this.flags.set(`${project}/${body.key}`, flag);
    return Promise.resolve(flag);
  };

  /**
   * Changes a flag's name, description, client-side exposure or tags after checking its version.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param flag - The flag key.
   * @returns The changed flag.
   */
  updateFlag: FlagvaneApi['updateFlag'] = (_org, project, flag, { version, ...change }) => {
    const fields: Partial<Flag> = {};
    if (change.name !== undefined) fields.name = change.name;
    if (change.description !== undefined) fields.description = change.description;
    if (change.client_side !== undefined) fields.client_side = change.client_side;
    if (change.tags !== undefined) fields.tags = change.tags;
    return Promise.resolve(this.bump(this.flags, `${project}/${flag}`, version, fields));
  };

  /**
   * Archives a flag after checking its version.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param flag - The flag key.
   * @param version - The version the caller read.
   * @returns The archived flag.
   */
  archiveFlag: FlagvaneApi['archiveFlag'] = (_org, project, flag, version) =>
    Promise.resolve(this.bump(this.flags, `${project}/${flag}`, version, { archived: true }));

  /**
   * Restores an archived flag after checking its version.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param flag - The flag key.
   * @param version - The version the caller read.
   * @returns The restored flag.
   */
  restoreFlag: FlagvaneApi['restoreFlag'] = (_org, project, flag, version) =>
    answer(() => {
      this.checkWritable();
      return this.bump(this.flags, `${project}/${flag}`, version, { archived: false });
    });

  /**
   * Reads a flag's configuration in one environment, off with the default targeting until saved.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param flag - The flag key.
   * @param environment - The environment key.
   * @returns The configuration.
   */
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

  /**
   * Saves a flag's configuration in one environment after checking its version.
   *
   * @param org - The org id.
   * @param project - The project key.
   * @param flag - The flag key.
   * @param environment - The environment key.
   * @param body - The new record's fields.
   * @returns The saved configuration.
   */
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

  /**
   * Mints an SDK key for a live environment, answering a placeholder secret.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param environment - The environment key.
   * @param body - The key's kind and name.
   * @returns The minted key and its placeholder secret.
   */
  mintSdkKey: FlagvaneApi['mintSdkKey'] = (_org, project, environment, body) =>
    answer(() => {
      if (this.lapsed) {
        throw billingLapsed();
      }
      this.found(this.environments, `${project}/${environment}`);
      const id = (this.sdkKeys.size + 1).toString(16).padStart(32, '0');
      const sdkKey = fakeSdkKey(project, environment, id, body.kind, body.name);
      this.sdkKeys.set(`${project}/${environment}/${id}`, sdkKey);
      const minted: MintedSdkKey = { sdk_key: sdkKey, secret: FAKE_SDK_SECRETS[body.kind] };
      return minted;
    });

  /**
   * Lists one page of an environment's SDK keys, revoked ones included.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param environment - The environment key.
   * @param options - The paging options.
   * @returns The page.
   */
  listSdkKeys: FlagvaneApi['listSdkKeys'] = (_org, project, environment, options) =>
    Promise.resolve(
      page(
        [...this.sdkKeys.values()].filter(
          (key) => key.project_key === project && key.environment_key === environment,
        ),
        this.pageSize,
        options?.cursor,
      ),
    );

  /**
   * Revokes an SDK key; revoking a revoked key keeps its first revocation time.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param environment - The environment key.
   * @param keyId - The key's id.
   * @returns The key as it now stands.
   */
  revokeSdkKey: FlagvaneApi['revokeSdkKey'] = (_org, project, environment, keyId) =>
    answer(() => {
      const storageKey = `${project}/${environment}/${keyId}`;
      const current = this.found(this.sdkKeys, storageKey);
      const revoked: SdkKey = { ...current, revoked_at: current.revoked_at ?? NOW };
      this.sdkKeys.set(storageKey, revoked);
      return revoked;
    });

  /**
   * Evaluates a flag: answers {@link FakeFlagvaneApi.evaluation} when set, or
   * the flag's default on variation as a static result.
   *
   * @param _org - The org id; the fake holds one org.
   * @param project - The project key.
   * @param environment - The environment key.
   * @param body - The flag key and the context.
   * @returns The evaluation.
   */
  evaluate: FlagvaneApi['evaluate'] = (_org, project, environment, body) =>
    answer(() => {
      this.found(this.environments, `${project}/${environment}`);
      const flag = this.found(this.flags, `${project}/${body.flag_key}`);
      if (this.evaluation !== undefined) {
        return this.evaluation;
      }
      const index = flag.defaults.on_variation;
      const result: Evaluation = {
        flag_key: flag.key,
        value: flag.variations[index]?.value ?? null,
        variation_index: index,
        reason: 'STATIC',
        rule_id: null,
        error_code: null,
        prerequisite_key: null,
        flag_version: 0,
      };
      return result;
    });

  /**
   * Deletes an org the signed-in user belongs to and answers its receipt.
   *
   * @param org - The org id.
   * @returns The deletion receipt.
   */
  deleteOrg: FlagvaneApi['deleteOrg'] = (org) => {
    const index = this.orgs.findIndex((summary) => summary.orgId === org);
    const deleted = this.orgs[index];
    if (deleted === undefined) {
      return Promise.reject(notFound(org));
    }
    this.orgs.splice(index, 1);
    this.deletedOrgs.push(org);
    const receipt: OrgDeletionReceipt = {
      orgId: deleted.orgId,
      shreddedAt: NOW,
      unrecoverableBy: FAKE_UNRECOVERABLE_BY,
    };
    return Promise.resolve(receipt);
  };
}

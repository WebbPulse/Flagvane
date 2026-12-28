/**
 * The console's URL scheme and the hook reading its parameters.
 */

import { VERIFY_EMAIL_PATH } from '@webbpulse/auth';
import { useParams } from 'react-router-dom';

/** The sign-in page's path. */
export const SIGN_IN_PATH = '/login';

/** Where the identity routes serve the `flagvane login` approval page. */
export const DEVICE_APPROVAL_PATH = '/api/auth/device';

/** The identity pages a signed-in visitor on sign-in may be handed back to. */
export const DEVICE_HAND_OFF_PATHS: readonly string[] = [DEVICE_APPROVAL_PATH];

/** The registration page's path. */
export const REGISTER_PATH = '/register';

/** The privacy policy's path. */
export const PRIVACY_PATH = '/privacy';

/** The terms of service's path. */
export const TERMS_PATH = '/terms';

/** The path an invite email links to, with the invite's token in the fragment. */
export const INVITES_PATH = '/invites';

/** The query parameter the sign-in page reads to say an address was just verified. */
export const VERIFIED_PARAM = 'verified';

/** The sign-in page's path, saying the visitor's email address was just verified. */
export const SIGN_IN_AFTER_VERIFY_PATH = `${SIGN_IN_PATH}?${VERIFIED_PARAM}=1`;

/**
 * The path a verification email links to, as the identity routes build it from
 * the console's base URL.
 */
export { VERIFY_EMAIL_PATH };

/**
 * The path of an org's project picker.
 *
 * @param org - The org id.
 * @returns The path.
 */
export function orgPath(org: string): string {
  return `/orgs/${encodeURIComponent(org)}`;
}

/** The query parameter Stripe Checkout returns to the billing page with. */
export const CHECKOUT_PARAM = 'checkout';

/**
 * The path of an org's billing page. The API builds the same path for Stripe
 * to return to.
 *
 * @param org - The org id.
 * @returns The path.
 */
export function billingPath(org: string): string {
  return `${orgPath(org)}/billing`;
}

/**
 * The path of an org's members page.
 *
 * @param org - The org id.
 * @returns The path.
 */
export function membersPath(org: string): string {
  return `${orgPath(org)}/members`;
}

/**
 * The path of a project's flag list.
 *
 * @param org - The org id.
 * @param project - The project key.
 * @returns The path.
 */
export function projectPath(org: string, project: string): string {
  return `${orgPath(org)}/projects/${encodeURIComponent(project)}`;
}

/**
 * The path of a project's environments page.
 *
 * @param org - The org id.
 * @param project - The project key.
 * @returns The path.
 */
export function environmentsPath(org: string, project: string): string {
  return `${projectPath(org, project)}/environments`;
}

/**
 * The path of a project's settings page.
 *
 * @param org - The org id.
 * @param project - The project key.
 * @returns The path.
 */
export function projectSettingsPath(org: string, project: string): string {
  return `${projectPath(org, project)}/settings`;
}

/**
 * The path of the form creating a flag in a project.
 *
 * @param org - The org id.
 * @param project - The project key.
 * @returns The path.
 */
export function newFlagPath(org: string, project: string): string {
  return `${projectPath(org, project)}/flags/new`;
}

/**
 * The path of a flag's edit page.
 *
 * @param org - The org id.
 * @param project - The project key.
 * @param flag - The flag key.
 * @returns The path.
 */
export function flagPath(org: string, project: string, flag: string): string {
  return `${projectPath(org, project)}/flags/${encodeURIComponent(flag)}`;
}

/**
 * The path of the page editing how a flag serves in one environment.
 *
 * @param org - The org id.
 * @param project - The project key.
 * @param flag - The flag key.
 * @param environment - The environment key.
 * @returns The path.
 */
export function flagTargetingPath(
  org: string,
  project: string,
  flag: string,
  environment: string,
): string {
  return `${flagPath(org, project, flag)}/environments/${encodeURIComponent(environment)}`;
}

/** A route parameter the console's paths carry. */
export type RouteParam = 'org' | 'project' | 'flag' | 'environment';

/**
 * Reads a route parameter that the matched route always defines.
 *
 * @param name - The parameter to read.
 * @returns Its value.
 * @throws Error When the matched route lacks it, a routing mistake.
 */
export function useRouteParam(name: RouteParam): string {
  const value = useParams()[name];
  if (value === undefined) {
    throw new Error(`The route has no :${name} parameter.`);
  }
  return value;
}

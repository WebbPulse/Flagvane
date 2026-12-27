/**
 * How org roles read on screen, and which of them a manager may hand out.
 */

import { ORG_ROLES, type OrgRole } from '@webbpulse/tenancy';
import type { SelectOption } from '@webbpulse/ui';

/** What each role is called on screen. */
export const ROLE_LABELS: Record<OrgRole, string> = {
  owner: 'Owner',
  admin: 'Admin',
  billing: 'Billing',
  member: 'Member',
  viewer: 'Viewer',
};

/**
 * The roles a manager may give someone, by the API's rule that only an owner
 * may make an owner.
 *
 * @param managerRole - The signed-in user's role, or null when they manage no one.
 * @returns The select options.
 */
export function grantableRoles(managerRole: OrgRole | null): SelectOption[] {
  return ORG_ROLES.filter((role) => role !== 'owner' || managerRole === 'owner').map((role) => ({
    value: role,
    label: ROLE_LABELS[role],
  }));
}

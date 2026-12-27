/**
 * Tests for the members page: who may do what, and how refusals read.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import type { OrgRole } from '@webbpulse/tenancy';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeAll, describe, expect, it } from 'vitest';

import {
  FAKE_ORG_ID,
  FakeFlagvaneApi,
  fakeMember,
  fakeOrg,
  LAST_OWNER_MESSAGE,
} from '../../testing/fake-api';
import { FAKE_USER_ID } from '../../testing/fake-auth';
import { renderConsole } from '../../testing/render';

/** The page's path. */
const PATH = `/orgs/${FAKE_ORG_ID}/members`;

beforeAll(() => {
  Element.prototype.scrollIntoView = () => undefined;
});

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

/**
 * Builds an org of the signed-in user and two others.
 *
 * @param role - The signed-in user's role.
 * @param other - The role of `user-2`.
 * @returns The API.
 */
function orgWith(role: OrgRole, other: OrgRole = 'member'): FakeFlagvaneApi {
  return new FakeFlagvaneApi()
    .seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', role))
    .seedMembers(
      fakeMember(FAKE_USER_ID, role),
      fakeMember('user-2', other),
      fakeMember('user-3', 'viewer'),
    );
}

/**
 * Finds a member's table row.
 *
 * @param userId - The member's user id.
 * @returns The row.
 */
async function rowOf(userId: string): Promise<HTMLElement> {
  const row = (await screen.findByText(userId, { selector: 'td code' })).closest('tr');
  if (row === null) {
    throw new Error(`${userId} is not in a table row.`);
  }
  return row;
}

/**
 * Opens a member's role select from the keyboard.
 *
 * @param userId - The member's user id.
 */
async function openRoles(userId: string): Promise<void> {
  const trigger = await screen.findByRole('combobox', { name: `Role of ${userId}` });
  trigger.focus();
  fireEvent.keyDown(trigger, { key: 'ArrowDown' });
  await screen.findByRole('listbox');
}

/**
 * Chooses a role for a member from the keyboard.
 *
 * @param userId - The member's user id.
 * @param label - The role's label.
 */
async function chooseRole(userId: string, label: string): Promise<void> {
  await openRoles(userId);
  fireEvent.keyDown(screen.getByRole('option', { name: label }), { key: 'Enter' });
}

/**
 * Opens a dialog with a button and presses its confirm button.
 *
 * @param opener - The accessible name of the button opening it.
 * @param confirm - The confirm button's name.
 * @returns The dialog.
 */
async function confirmThrough(opener: string, confirm: string): Promise<HTMLElement> {
  fireEvent.click(await screen.findByRole('button', { name: opener }));
  const dialog = await screen.findByRole('dialog');
  fireEvent.click(within(dialog).getByRole('button', { name: confirm }));
  return dialog;
}

describe('MembersPage', () => {
  it('lists every member with their role and marks the signed-in user', async () => {
    renderConsole(orgWith('owner'), PATH);
    expect(within(await rowOf(FAKE_USER_ID)).getByText('You')).toBeTruthy();
    expect(within(await rowOf('user-2')).queryByText('You')).toBeNull();
    expect(screen.getByText('3 members')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Members' }).getAttribute('aria-current')).toBe('page');
  });

  it('changes a member’s role from the keyboard and announces it', async () => {
    const api = orgWith('admin');
    renderConsole(api, PATH);
    await chooseRole('user-2', 'Viewer');
    expect(await screen.findByText('user-2 now has the role Viewer.')).toBeTruthy();
    expect(api.members[1]?.role).toBe('viewer');
    await waitFor(() => {
      expect(screen.getByRole('combobox', { name: 'Role of user-2' }).textContent).toContain(
        'Viewer',
      );
    });
  });

  it('removes a member only once confirmed, then moves focus to the outcome', async () => {
    const api = orgWith('owner');
    renderConsole(api, PATH);
    fireEvent.click(await screen.findByRole('button', { name: 'Remove user-2' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel' }));
    expect(api.members).toHaveLength(3);
    await confirmThrough('Remove user-2', 'Remove');
    const outcome = await screen.findByText('user-2 was removed from Acme.');
    await waitFor(() => {
      expect(screen.queryByText('user-2', { selector: 'td code' })).toBeNull();
      expect(document.activeElement).toBe(outcome);
    });
    expect(screen.getByText('2 members')).toBeTruthy();
  });

  it('leaves the organization and returns to the org list', async () => {
    const api = orgWith('viewer', 'owner');
    renderConsole(api, PATH);
    await rowOf(FAKE_USER_ID);
    await confirmThrough('Leave organization', 'Leave');
    expect(await screen.findByRole('heading', { name: 'Choose an organization' })).toBeTruthy();
    expect(api.members.map(({ user_id }) => user_id)).toEqual(['user-2', 'user-3']);
  });

  it('shows why the last owner may not leave, and keeps them', async () => {
    const api = orgWith('owner');
    renderConsole(api, PATH);
    await rowOf(FAKE_USER_ID);
    const dialog = await confirmThrough('Leave organization', 'Leave');
    expect((await within(dialog).findByRole('alert')).textContent).toBe(LAST_OWNER_MESSAGE);
    expect(api.members).toHaveLength(3);
  });

  it('confirms a change to one’s own role and shows the last-owner refusal', async () => {
    const api = orgWith('owner');
    renderConsole(api, PATH);
    await chooseRole(FAKE_USER_ID, 'Admin');
    const dialog = await screen.findByRole('dialog', { name: 'Change your own role?' });
    expect(api.members[0]?.role).toBe('owner');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Change role' }));
    expect((await within(dialog).findByRole('alert')).textContent).toBe(LAST_OWNER_MESSAGE);
    expect(api.members[0]?.role).toBe('owner');
  });

  it('drops the controls after one gives up managing members', async () => {
    renderConsole(orgWith('owner', 'owner'), PATH);
    await chooseRole(FAKE_USER_ID, 'Viewer');
    fireEvent.click(await screen.findByRole('button', { name: 'Change role' }));
    await waitFor(() => {
      expect(screen.queryByRole('combobox')).toBeNull();
      expect(screen.queryByRole('dialog')).toBeNull();
    });
  });

  it('keeps an admin away from owners and the owner role', async () => {
    renderConsole(orgWith('admin', 'owner'), PATH);
    await openRoles('user-3');
    expect(screen.getAllByRole('option').map(({ textContent }) => textContent)).not.toContain(
      'Owner',
    );
    expect(screen.queryByLabelText('Role of user-2')).toBeNull();
    expect(screen.queryByLabelText('Remove user-2')).toBeNull();
  });

  it.each(['viewer', 'member', 'billing'] as const)(
    'shows a %s the list without controls',
    async (role) => {
      renderConsole(orgWith(role, 'owner'), PATH);
      expect(within(await rowOf('user-2')).getByText('Owner')).toBeTruthy();
      await screen.findByRole('button', { name: 'Organization: Acme' });
      expect(screen.queryByRole('combobox')).toBeNull();
      expect(screen.queryByRole('button', { name: /^Remove/ })).toBeNull();
      expect(screen.getByRole('button', { name: 'Leave organization' })).toBeTruthy();
    },
  );

  it('makes a suspended organization’s list read-only but still lets one leave', async () => {
    const api = new FakeFlagvaneApi()
      .seedOrgs({ ...fakeOrg(FAKE_ORG_ID, 'Acme'), status: 'suspended' })
      .seedMembers(fakeMember(FAKE_USER_ID, 'owner'), fakeMember('user-2', 'owner'));
    renderConsole(api, PATH);
    await rowOf('user-2');
    await screen.findByRole('button', { name: 'Organization: Acme' });
    expect(screen.queryByRole('combobox')).toBeNull();
    expect(screen.getByRole('button', { name: 'Leave organization' })).toBeTruthy();
  });

  it('says a role change failed and re-reads the list', async () => {
    const api = orgWith('owner');
    renderConsole(api, PATH);
    await rowOf('user-2');
    api.members.splice(1, 1);
    await chooseRole('user-2', 'Admin');
    expect((await screen.findByRole('alert')).textContent).toBe('No such member in this org.');
    await waitFor(() => {
      expect(screen.queryByText('user-2', { selector: 'td code' })).toBeNull();
    });
  });

  it('shows a loading state, then the error with a retry that recovers', async () => {
    const api = orgWith('owner');
    api.memberFailure = 500;
    renderConsole(api, PATH);
    expect(await screen.findByRole('status', { name: 'Loading members' })).toBeTruthy();
    const retry = await screen.findByRole('button', { name: 'Retry' });
    api.memberFailure = undefined;
    fireEvent.click(retry);
    expect(await rowOf('user-2')).toBeTruthy();
  });

  it('says so when the list is empty', async () => {
    renderConsole(new FakeFlagvaneApi().seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme')), PATH);
    expect(await screen.findByText('This organization has no members.')).toBeTruthy();
  });

  it('has no accessibility violations, with and without a dialog open', async () => {
    const { baseElement } = renderConsole(orgWith('owner'), PATH);
    await rowOf('user-2');
    await screen.findByRole('combobox', { name: 'Role of user-2' });
    const options = { rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } };
    const page = await axe.run(baseElement, options);
    expect(page.violations.map(({ id }) => id)).toEqual([]);
    fireEvent.click(screen.getByRole('button', { name: 'Remove user-2' }));
    const dialog = await axe.run(await screen.findByRole('dialog'), options);
    expect(dialog.violations.map(({ id }) => id)).toEqual([]);
  });
});

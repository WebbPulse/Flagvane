/**
 * Tests for inviting people from the members page and managing what is pending.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import type { OrgRole } from '@webbpulse/tenancy';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeAll, describe, expect, it } from 'vitest';

import {
  FAKE_INVITEE,
  FAKE_ORG_ID,
  FakeFlagvaneApi,
  fakeInvite,
  fakeMember,
  fakeOrg,
} from '../../testing/fake-api';
import { FAKE_USER_ID } from '../../testing/fake-auth';
import { renderConsole } from '../../testing/render';

/** The members page's path. */
const PATH = `/orgs/${FAKE_ORG_ID}/members`;

beforeAll(() => {
  Element.prototype.scrollIntoView = () => undefined;
});

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

/**
 * Builds Acme with the signed-in user in a role.
 *
 * @param role - The role.
 * @returns The API.
 */
function orgAs(role: OrgRole): FakeFlagvaneApi {
  return new FakeFlagvaneApi()
    .seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', role))
    .seedMembers(fakeMember(FAKE_USER_ID, role), fakeMember('user-2', 'owner'));
}

/**
 * Types an address into the invite form and submits it.
 *
 * @param email - The address.
 */
async function invite(email: string): Promise<void> {
  const form = await screen.findByRole('form', { name: 'Invite someone' });
  fireEvent.change(within(form).getByLabelText('Email'), { target: { value: email } });
  fireEvent.click(within(form).getByRole('button', { name: 'Send invite' }));
}

describe('PendingInvites', () => {
  it('invites an address with a role chosen from the keyboard', async () => {
    const api = orgAs('admin');
    renderConsole(api, PATH);
    const role = await screen.findByRole('combobox', { name: 'Role' });
    role.focus();
    fireEvent.keyDown(role, { key: 'ArrowDown' });
    fireEvent.keyDown(await screen.findByRole('option', { name: 'Viewer' }), { key: 'Enter' });
    await invite(` ${FAKE_INVITEE} `);
    expect(await screen.findByText(`An invite was sent to ${FAKE_INVITEE}.`)).toBeTruthy();
    expect(api.invites).toMatchObject([{ email: FAKE_INVITEE, role: 'viewer' }]);
    expect(await screen.findByText(FAKE_INVITEE, { selector: 'td span' })).toBeTruthy();
    expect(screen.getByLabelText<HTMLInputElement>('Email').value).toBe('');
  });

  it('refuses a malformed address before calling the API', async () => {
    const api = orgAs('owner');
    renderConsole(api, PATH);
    await invite('grace');
    expect((await screen.findByRole('alert')).textContent).toBe('Enter a valid email address.');
    expect(api.invites).toEqual([]);
  });

  it('explains a full plan and keeps the address', async () => {
    const api = orgAs('owner');
    renderConsole(api, PATH);
    await screen.findByText('No invites are waiting.');
    api.inviteRefusal = { status: 402, code: 'seat_limit_reached' };
    await invite(FAKE_INVITEE);
    expect((await screen.findByRole('alert')).textContent).toMatch(/no free seat/);
    expect(screen.getByLabelText<HTMLInputElement>('Email').value).toBe(FAKE_INVITEE);
  });

  it('says when the invite was saved but its email did not go', async () => {
    const api = orgAs('owner');
    api.inviteMailSent = false;
    renderConsole(api, PATH);
    await invite(FAKE_INVITEE);
    expect((await screen.findByRole('alert')).textContent).toMatch(/its email was not sent/);
  });

  it('resends an expired invite', async () => {
    const api = orgAs('owner');
    api.invites.push(fakeInvite('invite-1', 'member', { expired: true }));
    renderConsole(api, PATH);
    expect(await screen.findByText('Expired')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: `Resend the invite to ${FAKE_INVITEE}` }));
    expect(await screen.findByText(`An invite was sent to ${FAKE_INVITEE}.`)).toBeTruthy();
    expect(api.resentInvites).toEqual(['invite-1']);
    await waitFor(() => {
      expect(screen.queryByText('Expired')).toBeNull();
    });
  });

  it('says a resend failed and re-reads the list', async () => {
    const api = orgAs('owner');
    api.invites.push(fakeInvite('invite-1'));
    renderConsole(api, PATH);
    const resend = await screen.findByRole('button', { name: /^Resend/ });
    api.invites.splice(0, 1);
    fireEvent.click(resend);
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(await screen.findByText('No invites are waiting.')).toBeTruthy();
  });

  it('revokes only once confirmed, then moves focus to the outcome', async () => {
    const api = orgAs('admin');
    api.invites.push(fakeInvite('invite-1'));
    renderConsole(api, PATH);
    fireEvent.click(
      await screen.findByRole('button', { name: `Revoke the invite to ${FAKE_INVITEE}` }),
    );
    const dialog = await screen.findByRole('dialog');
    expect(api.invites).toHaveLength(1);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Revoke' }));
    const outcome = await screen.findByText(`The invite to ${FAKE_INVITEE} was revoked.`);
    await waitFor(() => {
      expect(document.activeElement).toBe(outcome);
    });
    expect(screen.getByText('No invites are waiting.')).toBeTruthy();
  });

  it('keeps an admin away from owner invites and the owner role', async () => {
    const api = orgAs('admin');
    api.invites.push(fakeInvite('invite-1', 'owner'));
    renderConsole(api, PATH);
    expect(await screen.findByText(FAKE_INVITEE)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^(Resend|Revoke)/ })).toBeNull();
    fireEvent.keyDown(screen.getByRole('combobox', { name: 'Role' }), { key: 'ArrowDown' });
    await screen.findByRole('listbox');
    expect(screen.queryByRole('option', { name: 'Owner' })).toBeNull();
  });

  it.each(['viewer', 'member', 'billing'] as const)('shows a %s no invites', async (role) => {
    const api = orgAs(role);
    renderConsole(api, PATH);
    await screen.findByText('2 members');
    await screen.findByRole('button', { name: 'Organization: Acme' });
    expect(screen.queryByRole('form', { name: 'Invite someone' })).toBeNull();
    expect(api.requestedUrls.some((url) => url.includes('/invites'))).toBe(false);
  });

  it('offers a retry when the invites cannot be loaded', async () => {
    const api = orgAs('owner');
    api.inviteRefusal = { status: 500, code: 'internal_error' };
    renderConsole(api, PATH);
    const retry = await screen.findByRole('button', { name: 'Retry' });
    api.inviteRefusal = undefined;
    fireEvent.click(retry);
    expect(await screen.findByText('No invites are waiting.')).toBeTruthy();
  });

  it('has no accessibility violations', async () => {
    const api = orgAs('owner');
    api.invites.push(fakeInvite('invite-1'), fakeInvite('invite-2', 'admin', { expired: true }));
    const { baseElement } = renderConsole(api, PATH);
    await screen.findByText('Expired');
    const result = await axe.run(baseElement, {
      rules: { 'color-contrast': { enabled: false }, region: { enabled: false } },
    });
    expect(result.violations.map(({ id }) => id)).toEqual([]);
  });
});

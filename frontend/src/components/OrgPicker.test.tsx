/**
 * Tests for the org picker's create flow: the empty state, creating an org
 * and landing in it, and the refusals.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { FAKE_ORG_ID, FakeFlagvaneApi, fakeOrg } from '../testing/fake-api';
import { renderConsole } from '../testing/render';
import { slugFromName } from './org-slug';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

/**
 * Finds the create form once the org list has loaded.
 *
 * @returns The form element.
 */
async function createForm(): Promise<HTMLElement> {
  return screen.findByRole('form', { name: 'Create organization' });
}

describe('OrgPicker', () => {
  it('shows only the loading state while the org list is pending', async () => {
    const api = new FakeFlagvaneApi();
    api.listMyOrgs = () => new Promise<never>(() => undefined);
    renderConsole(api, '/');

    expect(await screen.findByText('Loading organizations…')).toBeTruthy();
    expect(screen.queryByRole('form', { name: 'Create organization' })).toBeNull();
    expect(screen.queryByText(/not a member of any organization/)).toBeNull();
  });

  it('offers to create an org when the user belongs to none', async () => {
    renderConsole(new FakeFlagvaneApi(), '/');

    expect(
      await screen.findByText(
        'You are not a member of any organization yet. Create one to get started.',
      ),
    ).toBeTruthy();
    const form = await createForm();
    expect(within(form).getByRole('button', { name: 'Create organization' })).toBeTruthy();
  });

  it('still offers to create an org when the user has some', async () => {
    renderConsole(new FakeFlagvaneApi().seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme')), '/');

    expect(await screen.findByRole('link', { name: 'Acme' })).toBeTruthy();
    expect(await createForm()).toBeTruthy();
    expect(screen.queryByText(/not a member of any organization/)).toBeNull();
  });

  it('creates an org from its name and lands in it as owner', async () => {
    const api = new FakeFlagvaneApi();
    renderConsole(api, '/');
    const form = await createForm();

    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Acme Inc.' } });
    expect(within(form).getByLabelText<HTMLInputElement>('Slug').value).toBe('acme-inc');
    fireEvent.click(within(form).getByRole('button', { name: 'Create organization' }));

    expect(await screen.findByRole('heading', { name: 'Projects' })).toBeTruthy();
    expect(await screen.findByText('This organization has no projects yet.')).toBeTruthy();
    expect(api.orgs).toEqual([
      expect.objectContaining({ name: 'Acme Inc.', slug: 'acme-inc', role: 'owner' }),
    ]);
  });

  it('keeps a slug the user typed when the name changes', async () => {
    const api = new FakeFlagvaneApi();
    renderConsole(api, '/');
    const form = await createForm();

    fireEvent.change(within(form).getByLabelText('Slug'), { target: { value: 'acme-hq' } });
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Acme' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Create organization' }));

    expect(await screen.findByRole('heading', { name: 'Projects' })).toBeTruthy();
    expect(api.orgs.map((org) => org.slug)).toEqual(['acme-hq']);
  });

  it('refuses a malformed slug without calling the API', async () => {
    const api = new FakeFlagvaneApi();
    renderConsole(api, '/');
    const form = await createForm();

    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Acme' } });
    fireEvent.change(within(form).getByLabelText('Slug'), { target: { value: 'Acme!' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Create organization' }));

    expect(
      await screen.findByText('slug: Use 3 to 40 lowercase letters, digits and inner hyphens.'),
    ).toBeTruthy();
    expect(api.orgs).toEqual([]);
  });

  it('says when the slug is taken and stays on the picker', async () => {
    const api = new FakeFlagvaneApi().seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme'));
    renderConsole(api, '/');
    const form = await createForm();

    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Acme' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Create organization' }));

    expect(await screen.findByText('That slug is already taken.')).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Choose an organization' })).toBeTruthy();
    expect(api.orgs).toHaveLength(1);
  });
});

describe('slugFromName', () => {
  it.each([
    ['Acme', 'acme'],
    ['  Acme   Inc. ', 'acme-inc'],
    ['Ünïcode & Co', 'n-code-co'],
    ['---', ''],
    [`${'a'.repeat(39)} b`, 'a'.repeat(39)],
  ])('turns %j into %j', (name, slug) => {
    expect(slugFromName(name)).toBe(slug);
  });
});

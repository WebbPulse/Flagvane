/**
 * Tests for the environments page: listing, creating, editing, archiving and
 * restoring, with version conflicts, lapsed billing and read-only access.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import type { OrgRole } from '@webbpulse/tenancy';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { Environment } from '../../api/schemas';
import { projectPath } from '../../routes';
import {
  FAKE_ORG_ID,
  FakeFlagvaneApi,
  fakeEnvironment,
  fakeOrg,
  fakeProject,
} from '../../testing/fake-api';
import {
  scrollToListEnd,
  stubIntersectionObserver,
} from '../../testing/fake-intersection-observer';
import { renderConsole } from '../../testing/render';
import { consoleNav } from '../registry';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
  vi.unstubAllGlobals();
});

/** The environments page of the seeded project. */
const PATH = `${projectPath(FAKE_ORG_ID, 'web')}/environments`;

/** A live environment of the seeded project. */
const STAGING = fakeEnvironment('web', 'staging', 'Staging');

/** An archived environment of the seeded project. */
const OLD: Environment = { ...fakeEnvironment('web', 'old', 'Old'), archived: true, version: 2 };

/**
 * Builds an org whose project holds some environments.
 *
 * @param environments - The environments.
 * @param role - The signed-in user's role.
 * @returns The API.
 */
function orgWith(environments: Environment[], role: OrgRole = 'member'): FakeFlagvaneApi {
  return new FakeFlagvaneApi()
    .seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', role))
    .seed(fakeProject('web', 'Web app'), environments, []);
}

/**
 * Opens a dialog with a button, once the button is there.
 *
 * @param name - The button's name.
 * @returns The dialog.
 */
async function openDialog(name: string): Promise<HTMLElement> {
  fireEvent.click(await screen.findByRole('button', { name }));
  return screen.findByRole('dialog');
}

/**
 * Types into a dialog's field.
 *
 * @param dialog - The dialog.
 * @param label - The field's label.
 * @param value - The new value.
 */
function type(dialog: HTMLElement, label: RegExp, value: string): void {
  fireEvent.change(within(dialog).getByRole('textbox', { name: label }), { target: { value } });
}

/**
 * Presses a dialog's button.
 *
 * @param dialog - The dialog.
 * @param name - The button's name.
 */
function press(dialog: HTMLElement, name: string): void {
  fireEvent.click(within(dialog).getByRole('button', { name }));
}

describe('listing', () => {
  it('shows the live environments, and the archived ones on request', async () => {
    renderConsole(orgWith([STAGING, OLD]), PATH);

    expect(await screen.findByText('Environments: 1')).toBeTruthy();
    expect(screen.getByRole('cell', { name: /Staging/ })).toBeTruthy();
    expect(screen.queryByRole('cell', { name: /Old/ })).toBeNull();

    fireEvent.click(screen.getByRole('switch', { name: 'Show archived' }));

    expect(await screen.findByText('Environments: 2')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Restore Old' })).toBeTruthy();
  });

  it('reads the next page at the end of the list, and counts only what it knows', async () => {
    stubIntersectionObserver();
    const api = orgWith([STAGING, fakeEnvironment('web', 'qa', 'QA')]);
    api.pageSize = 1;
    renderConsole(api, PATH);

    expect(await screen.findByText('Environments: 1+')).toBeTruthy();
    await scrollToListEnd();

    expect(await screen.findByText('Environments: 2')).toBeTruthy();
  });

  it('shows a skeleton and no count while loading', async () => {
    const api = orgWith([]);
    vi.spyOn(api, 'listEnvironments').mockReturnValue(new Promise(() => undefined));
    renderConsole(api, PATH);

    expect(await screen.findByRole('status', { name: 'Loading environments' })).toBeTruthy();
    expect(screen.queryByText(/^Environments: /)).toBeNull();
    expect(screen.queryByText('This project has no live environments.')).toBeNull();
  });

  it('says when there are none', async () => {
    renderConsole(orgWith([]), PATH);

    expect(await screen.findByText('This project has no live environments.')).toBeTruthy();
  });

  it('offers a retry when the list cannot be loaded', async () => {
    const api = orgWith([STAGING]);
    vi.spyOn(api, 'listEnvironments').mockRejectedValueOnce(new Error('offline'));
    renderConsole(api, PATH);

    fireEvent.click(await screen.findByRole('button', { name: /try again|retry/i }));

    expect(await screen.findByRole('cell', { name: /Staging/ })).toBeTruthy();
  });

  it('offers a viewer no changes', async () => {
    renderConsole(orgWith([STAGING], 'viewer'), PATH);

    expect(await screen.findByRole('cell', { name: /Staging/ })).toBeTruthy();
    expect(await screen.findByText(/can view environments but not change them/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'New environment' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Edit Staging' })).toBeNull();
  });
});

describe('creating', () => {
  it('creates an environment with a key taken from its name, and lists it', async () => {
    const api = orgWith([STAGING]);
    renderConsole(api, PATH);

    const dialog = await openDialog('New environment');
    type(dialog, /^Name/, 'Load test');
    press(dialog, 'Create environment');

    expect(await screen.findByRole('button', { name: 'Edit Load test' })).toBeTruthy();
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(api.environments.get('web/load-test')?.name).toBe('Load test');
  });

  it('shows a taken key beside the key', async () => {
    renderConsole(orgWith([STAGING]), PATH);

    const dialog = await openDialog('New environment');
    type(dialog, /^Name/, 'Staging');
    press(dialog, 'Create environment');

    expect(await within(dialog).findByText(/key already exists/)).toBeTruthy();
    expect(within(dialog).getByRole('textbox', { name: /^Key/ }).getAttribute('aria-invalid')).toBe(
      'true',
    );
  });

  it('refuses an empty form without calling the API', async () => {
    const api = orgWith([]);
    const create = vi.spyOn(api, 'createEnvironment');
    renderConsole(api, PATH);

    const dialog = await openDialog('New environment');
    press(dialog, 'Create environment');

    expect(
      within(dialog).getByRole('textbox', { name: /^Name/ }).getAttribute('aria-invalid'),
    ).toBe('true');
    expect(create).not.toHaveBeenCalled();
  });

  it('shows the way to billing when the subscription lapsed', async () => {
    const api = orgWith([]);
    api.lapsed = true;
    renderConsole(api, PATH);

    const dialog = await openDialog('New environment');
    type(dialog, /^Name/, 'Staging');
    press(dialog, 'Create environment');

    expect(await within(dialog).findByRole('link', { name: 'Update billing' })).toBeTruthy();
  });
});

describe('editing', () => {
  it('saves a new name', async () => {
    const api = orgWith([STAGING]);
    renderConsole(api, PATH);

    const dialog = await openDialog('Edit Staging');
    type(dialog, /^Name/, 'Pre-production');
    press(dialog, 'Save changes');

    expect(await screen.findByRole('button', { name: 'Edit Pre-production' })).toBeTruthy();
    expect(api.environments.get('web/staging')).toMatchObject({
      name: 'Pre-production',
      version: 2,
    });
  });

  it('saves nothing over a change made elsewhere, and reloads on request', async () => {
    const api = orgWith([STAGING]);
    renderConsole(api, PATH);
    const dialog = await openDialog('Edit Staging');
    api.environments.set('web/staging', { ...STAGING, name: 'Renamed elsewhere', version: 5 });

    type(dialog, /^Name/, 'Mine');
    press(dialog, 'Save changes');

    expect((await within(dialog).findByRole('alert')).textContent).toMatch(/nothing was saved/);
    press(dialog, 'Reload environments');
    expect(await screen.findByRole('button', { name: 'Edit Renamed elsewhere' })).toBeTruthy();
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});

describe('archiving and restoring', () => {
  it('archives only after a confirmation that explains the SDK keys stop', async () => {
    const api = orgWith([STAGING]);
    renderConsole(api, PATH);

    const dialog = await openDialog('Archive Staging');
    expect(dialog.textContent).toMatch(/SDK keys stop serving/);
    expect(api.environments.get('web/staging')?.archived).toBe(false);
    press(dialog, 'Archive');

    expect(await screen.findByText('Staging was archived.')).toBeTruthy();
    expect(await screen.findByText('This project has no live environments.')).toBeTruthy();
    expect(api.environments.get('web/staging')?.archived).toBe(true);
    await waitFor(() => {
      expect(document.activeElement).toBe(screen.getByRole('group', { name: 'Environment list' }));
    });
  });

  it('names a production environment as one', async () => {
    renderConsole(orgWith([fakeEnvironment('web', 'production', 'Production')]), PATH);

    const dialog = await openDialog('Archive Production');

    expect(dialog.textContent).toMatch(/This is a production environment/);
  });

  it('restores an archived environment', async () => {
    const api = orgWith([OLD]);
    renderConsole(api, PATH);

    fireEvent.click(await screen.findByRole('switch', { name: 'Show archived' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Restore Old' }));

    expect(await screen.findByRole('button', { name: 'Archive Old' })).toBeTruthy();
    expect(api.environments.get('web/old')).toMatchObject({ archived: false, version: 3 });
  });

  it('reloads the list instead of archiving an environment someone else changed', async () => {
    const api = orgWith([STAGING]);
    renderConsole(api, PATH);
    const dialog = await openDialog('Archive Staging');
    api.environments.set('web/staging', { ...STAGING, name: 'Renamed elsewhere', version: 5 });

    press(dialog, 'Archive');

    expect((await screen.findByRole('alert')).textContent).toMatch(/nothing was changed/);
    expect(await screen.findByRole('button', { name: 'Archive Renamed elsewhere' })).toBeTruthy();
    expect(api.environments.get('web/staging')?.archived).toBe(false);
  });
});

describe('the page', () => {
  it('has no axe violations, with its dialogs closed or open', async () => {
    const options = { rules: { 'color-contrast': { enabled: false } } };
    renderConsole(orgWith([STAGING]), PATH);
    await screen.findByRole('button', { name: 'Edit Staging' });
    expect((await axe.run(document.body, options)).violations).toEqual([]);

    const dialog = await openDialog('New environment');
    expect((await axe.run(dialog, options)).violations).toEqual([]);
  });

  it('declares its link under Project', () => {
    expect(consoleNav('project')).toContainEqual({
      label: 'Environments',
      section: 'Project',
      order: 10,
      pattern: '/orgs/:org/projects/:project/environments',
    });
  });
});

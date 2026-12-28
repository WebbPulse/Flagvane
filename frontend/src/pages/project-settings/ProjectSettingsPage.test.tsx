/**
 * Tests for the project settings page: saving, field errors, version
 * conflicts, archiving and read-only access.
 */

import { ApiError } from '@webbpulse/api-client';
import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import type { OrgRole } from '@webbpulse/tenancy';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { projectSettingsPath } from '../../routes';
import { FAKE_ORG_ID, FakeFlagvaneApi, fakeOrg, fakeProject } from '../../testing/fake-api';
import { renderConsole } from '../../testing/render';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

/** The settings page of the seeded project. */
const PATH = projectSettingsPath(FAKE_ORG_ID, 'web');

/**
 * Builds an org holding one project.
 *
 * @param role - The signed-in user's role.
 * @returns The API.
 */
function orgWithProject(role: OrgRole = 'member'): FakeFlagvaneApi {
  return new FakeFlagvaneApi()
    .seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', role))
    .seed(fakeProject('web', 'Web app'), [], []);
}

/**
 * Finds the form's name input once it can be edited.
 *
 * @returns The input.
 */
async function editableName(): Promise<HTMLElement> {
  await screen.findByRole('button', { name: 'Save changes' });
  return screen.getByRole('textbox', { name: 'Name' });
}

/**
 * Types a new name and saves.
 *
 * @param name - The name.
 */
async function saveName(name: string): Promise<void> {
  fireEvent.change(await editableName(), { target: { value: name } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
}

/** Opens the archive confirmation and confirms it. */
async function confirmArchive(): Promise<void> {
  fireEvent.click(await screen.findByRole('button', { name: 'Archive project' }));
  const dialog = await screen.findByRole('dialog', { name: 'Archive Web app?' });
  fireEvent.click(within(dialog).getByRole('button', { name: 'Archive' }));
}

/**
 * Changes the project the way another user would, behind the page's back.
 *
 * @param api - The API.
 */
function renameElsewhere(api: FakeFlagvaneApi): void {
  api.projects.set('web', { ...fakeProject('web', 'Renamed elsewhere'), version: 7 });
}

describe('saving', () => {
  it('saves the name and description and says so', async () => {
    const api = orgWithProject();
    renderConsole(api, PATH);
    fireEvent.change(await editableName(), { target: { value: 'Web console' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Description' }), {
      target: { value: 'The customer console.' },
    });

    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    expect(await screen.findByText('Project saved.')).toBeTruthy();
    expect(api.projects.get('web')).toMatchObject({
      name: 'Web console',
      description: 'The customer console.',
    });
  });

  it('saves twice in a row without a conflict', async () => {
    const api = orgWithProject();
    renderConsole(api, PATH);

    await saveName('First');
    await waitFor(() => {
      expect(api.projects.get('web')?.name).toBe('First');
    });
    await screen.findByText('Project saved.');
    await saveName('Second');

    await waitFor(() => {
      expect(api.projects.get('web')?.name).toBe('Second');
    });
    expect(screen.queryByRole('button', { name: 'Reload project' })).toBeNull();
  });

  it('checks the name before calling the API', async () => {
    const api = orgWithProject();
    const update = vi.spyOn(api, 'updateProject');
    renderConsole(api, PATH);

    await saveName(' ');

    expect(await screen.findByText('Enter a name.')).toBeTruthy();
    expect(update).not.toHaveBeenCalled();
  });

  it('shows the errors the API gives beside their fields', async () => {
    const api = orgWithProject();
    vi.spyOn(api, 'updateProject').mockRejectedValue(
      new ApiError({
        status: 422,
        statusText: 'Unprocessable Entity',
        body: {
          success: false,
          status: 422,
          message: 'The request is invalid.',
          request_id: 'req-fake',
          details: [{ field: 'name', message: 'That name is refused.' }],
        },
        url: 'fake',
        method: 'PATCH',
      }),
    );
    renderConsole(api, PATH);

    await saveName('Refused');

    expect(await screen.findByText('That name is refused.')).toBeTruthy();
    expect(screen.getByRole('textbox', { name: 'Name' }).getAttribute('aria-invalid')).toBe('true');
    expect(screen.queryByText('The request is invalid.')).toBeNull();
  });

  it('shows the read-only notice when the subscription lapsed', async () => {
    const api = orgWithProject();
    api.lapsed = true;
    renderConsole(api, PATH);

    await saveName('Refused');

    expect((await screen.findByRole('alert')).textContent).toMatch(/subscription has lapsed/);
    expect(screen.getByRole('link', { name: 'Update billing' })).toBeTruthy();
  });
});

describe('a version conflict', () => {
  it('asks for a reload instead of overwriting, then saves over the new version', async () => {
    const api = orgWithProject();
    renderConsole(api, PATH);
    await editableName();
    renameElsewhere(api);

    await saveName('Mine');

    const reload = await screen.findByRole('button', { name: 'Reload project' });
    expect(api.projects.get('web')?.name).toBe('Renamed elsewhere');
    fireEvent.click(reload);
    expect(await screen.findByDisplayValue('Renamed elsewhere')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Reload project' })).toBeNull();

    await saveName('Agreed');
    await waitFor(() => {
      expect(api.projects.get('web')?.name).toBe('Agreed');
    });
  });

  it('keeps the edits when the reload fails', async () => {
    const api = orgWithProject();
    renderConsole(api, PATH);
    await editableName();
    renameElsewhere(api);
    await saveName('Mine');
    const reload = await screen.findByRole('button', { name: 'Reload project' });
    vi.spyOn(api, 'getProject').mockRejectedValue(new Error('offline'));

    fireEvent.click(reload);

    expect(await screen.findByText('The project could not be reloaded.')).toBeTruthy();
    expect(screen.getByDisplayValue('Mine')).toBeTruthy();
  });

  it('stops an archive too', async () => {
    const api = orgWithProject();
    renderConsole(api, PATH);
    await editableName();
    renameElsewhere(api);

    await confirmArchive();

    expect(await screen.findByRole('button', { name: 'Reload project' })).toBeTruthy();
    expect(api.projects.get('web')?.archived).toBe(false);
  });
});

describe('archiving', () => {
  it('asks first, then returns to the project list and says so', async () => {
    const api = orgWithProject();
    renderConsole(api, PATH);

    fireEvent.click(await screen.findByRole('button', { name: 'Archive project' }));
    const dialog = await screen.findByRole('dialog', { name: 'Archive Web app?' });
    expect(api.projects.get('web')?.archived).toBe(false);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Archive' }));

    expect(await screen.findByRole('heading', { name: 'Projects' })).toBeTruthy();
    expect(await screen.findByText('Web app was archived.')).toBeTruthy();
    expect(await screen.findByText('This organization has no projects yet.')).toBeTruthy();
    expect(api.projects.get('web')?.archived).toBe(true);
  });

  it('says why it was refused and stays on the page', async () => {
    const api = orgWithProject();
    api.lapsed = true;
    renderConsole(api, PATH);

    await confirmArchive();

    expect((await screen.findByRole('alert')).textContent).toMatch(/subscription has lapsed/);
    expect(screen.getByRole('link', { name: 'Update billing' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Project settings' })).toBeTruthy();
  });
});

describe('read-only access', () => {
  it('shows a viewer the settings without the controls', async () => {
    renderConsole(orgWithProject('viewer'), PATH);

    expect(await screen.findByText(/^Your role can view these settings/)).toBeTruthy();
    expect(screen.getByDisplayValue('Web app').hasAttribute('readonly')).toBe(true);
    expect(screen.queryByRole('button', { name: 'Save changes' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Archive project' })).toBeNull();
  });

  it('shows an archived project without the controls', async () => {
    const api = orgWithProject();
    api.projects.set('web', { ...fakeProject('web', 'Web app'), archived: true });
    renderConsole(api, PATH);

    expect(await screen.findByText(/^This project is archived/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Save changes' })).toBeNull();
  });
});

describe('the page', () => {
  it('is the only project link marked current', async () => {
    renderConsole(orgWithProject(), PATH);
    await editableName();

    const nav = within(screen.getByRole('navigation', { name: 'Console' }));
    expect(nav.getByRole('link', { name: 'Settings' }).getAttribute('aria-current')).toBe('page');
    expect(nav.getByRole('link', { name: 'Flags' }).getAttribute('aria-current')).not.toBe('page');
  });

  it('says when the project cannot be loaded', async () => {
    renderConsole(orgWithProject(), projectSettingsPath(FAKE_ORG_ID, 'gone'));

    expect(await screen.findByText(/gone not found|not found/)).toBeTruthy();
  });

  it('has no axe violations, with or without the dialog', async () => {
    renderConsole(orgWithProject(), PATH);
    const options = { rules: { 'color-contrast': { enabled: false } } };
    await editableName();
    expect((await axe.run(document.body, options)).violations).toEqual([]);

    fireEvent.click(screen.getByRole('button', { name: 'Archive project' }));
    const dialog = await screen.findByRole('dialog');
    expect((await axe.run(dialog, options)).violations).toEqual([]);
  });
});

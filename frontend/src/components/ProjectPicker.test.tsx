/**
 * Tests for the project picker: its paging, creating a project and restoring
 * an archived one.
 */

import { ApiError } from '@webbpulse/api-client';
import { DEFAULT_POLL_INTERVAL_MS, clearPolledQueryCache } from '@webbpulse/api-client/react';
import type { OrgRole } from '@webbpulse/tenancy';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { FAKE_ORG_ID, FakeFlagvaneApi, fakeOrg, fakeProject } from '../testing/fake-api';
import { scrollToListEnd, stubIntersectionObserver } from '../testing/fake-intersection-observer';
import { renderConsole } from '../testing/render';

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  cleanup();
  clearPolledQueryCache();
});

/**
 * Builds an API holding three projects, served two to a page.
 *
 * @returns The API.
 */
function paged(): FakeFlagvaneApi {
  const api = new FakeFlagvaneApi()
    .seed(fakeProject('web', 'Web app'), [], [])
    .seed(fakeProject('ios', 'iOS app'), [], [])
    .seed(fakeProject('api', 'Public API'), [], []);
  api.pageSize = 2;
  return api;
}

describe('ProjectPicker', () => {
  it('draws page one after a single read and counts it as a lower bound', async () => {
    stubIntersectionObserver();
    const api = paged();
    const list = vi.spyOn(api, 'listProjects');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);

    expect(await screen.findByRole('link', { name: 'Web app' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'iOS app' })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Public API' })).toBeNull();
    expect(screen.getByText('Projects: 2+')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /load more/i })).toBeNull();
    expect(list).toHaveBeenCalledTimes(1);
  });

  it('appends the next page at the end of the list and then gives the exact count', async () => {
    stubIntersectionObserver();
    const api = paged();
    const list = vi.spyOn(api, 'listProjects');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);
    await screen.findByRole('link', { name: 'Web app' });

    await scrollToListEnd();

    expect(await screen.findByRole('link', { name: 'Public API' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Web app' })).toBeTruthy();
    expect(screen.getByText('Projects: 3')).toBeTruthy();
    expect(list).toHaveBeenCalledTimes(2);
  });

  it('keeps the loaded projects when a later page fails, and reads it on retry', async () => {
    stubIntersectionObserver();
    const api = paged();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);
    await screen.findByRole('link', { name: 'Web app' });
    vi.spyOn(api, 'listProjects').mockRejectedValueOnce(new Error('offline'));

    await scrollToListEnd();
    fireEvent.click(await screen.findByRole('button', { name: 'Retry' }));

    expect(await screen.findByRole('link', { name: 'Public API' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Web app' })).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('re-reads page one on the poll interval and keeps later pages', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = paged();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);
    expect(await screen.findByRole('link', { name: 'Public API' })).toBeTruthy();

    api.projects.set('web', fakeProject('web', 'Web console'));
    await vi.advanceTimersByTimeAsync(DEFAULT_POLL_INTERVAL_MS);

    expect(await screen.findByRole('link', { name: 'Web console' })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Web app' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Public API' })).toBeTruthy();
  });

  it('says when the org has no projects', async () => {
    renderConsole(new FakeFlagvaneApi(), `/orgs/${FAKE_ORG_ID}`);

    expect(await screen.findByText('This organization has no projects yet.')).toBeTruthy();
    expect(
      screen.getByText('A project holds a set of feature flags and the environments they run in.'),
    ).toBeTruthy();
  });

  it('creates the first project from the empty state', async () => {
    const api = new FakeFlagvaneApi().seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', 'member'));
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);

    fireEvent.click(await screen.findByRole('button', { name: 'Create your first project' }));
    submitCreate(await screen.findByRole('dialog', { name: 'New project' }), 'Mobile App');

    expect(await screen.findByRole('heading', { name: 'Flags' })).toBeTruthy();
    expect(api.projects.get('mobile-app')?.name).toBe('Mobile App');
  });

  it('offers only the first-project button while the org has no projects', async () => {
    const api = new FakeFlagvaneApi().seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', 'member'));
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);

    expect(await screen.findByRole('button', { name: 'Create your first project' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'New project' })).toBeNull();
  });

  it('offers only the header button once the org has a project', async () => {
    renderConsole(orgWithArchived(), `/orgs/${FAKE_ORG_ID}`);

    expect(await screen.findByRole('button', { name: 'New project' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Web app' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Create your first project' })).toBeNull();
  });

  it('keeps the header button hidden on both tabs with only archived projects', async () => {
    const api = new FakeFlagvaneApi()
      .seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', 'member'))
      .seed({ ...fakeProject('old', 'Old site'), archived: true }, [], []);
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);

    expect(await screen.findByRole('button', { name: 'Create your first project' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'New project' })).toBeNull();

    await openArchived();

    expect(await screen.findByRole('button', { name: 'Restore Old site' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'New project' })).toBeNull();
  });

  it('keeps the header button when the projects cannot be loaded', async () => {
    const api = new FakeFlagvaneApi().seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', 'member'));
    vi.spyOn(api, 'listProjects').mockRejectedValue(new Error('network'));
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);

    expect(await screen.findByRole('button', { name: 'New project' })).toBeTruthy();
  });

  it('does not offer the first project to members who may only read', async () => {
    const api = new FakeFlagvaneApi().seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', 'viewer'));
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);

    expect(await screen.findByText('This organization has no projects yet.')).toBeTruthy();
    expect(await screen.findByRole('button', { name: 'Organization: Acme' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Create your first project' })).toBeNull();
  });

  it('links to billing only from the navigation', async () => {
    renderConsole(new FakeFlagvaneApi(), `/orgs/${FAKE_ORG_ID}`);
    await screen.findByText('This organization has no projects yet.');

    expect(within(screen.getByRole('main')).queryByRole('link', { name: 'Billing' })).toBeNull();
  });
});

/**
 * Builds an org holding a live project and an archived one.
 *
 * @param role - The signed-in user's role.
 * @returns The API.
 */
function orgWithArchived(role: OrgRole = 'member'): FakeFlagvaneApi {
  return new FakeFlagvaneApi()
    .seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', role))
    .seed(fakeProject('web', 'Web app'), [], [])
    .seed({ ...fakeProject('old', 'Old site'), archived: true }, [], []);
}

/**
 * Opens the create dialog.
 *
 * @returns The dialog.
 */
async function openCreate(): Promise<HTMLElement> {
  fireEvent.click(await screen.findByRole('button', { name: 'New project' }));
  return screen.findByRole('dialog', { name: 'New project' });
}

/**
 * Fills the create form and submits it.
 *
 * @param dialog - The open dialog.
 * @param name - The project's name.
 * @param key - The key to type, or undefined to keep the suggested one.
 */
function submitCreate(dialog: HTMLElement, name: string, key?: string): void {
  const form = within(dialog);
  fireEvent.change(form.getByRole('textbox', { name: 'Name' }), { target: { value: name } });
  if (key !== undefined) {
    fireEvent.change(form.getByRole('textbox', { name: 'Key' }), { target: { value: key } });
  }
  fireEvent.click(form.getByRole('button', { name: 'Create project' }));
}

/** Opens the archived tab. */
async function openArchived(): Promise<void> {
  const tab = await screen.findByRole('tab', { name: 'Archived' });
  fireEvent.mouseDown(tab, { button: 0 });
}

describe('creating a project', () => {
  it('suggests a key from the name and opens the new project', async () => {
    const api = orgWithArchived();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);

    submitCreate(await openCreate(), 'Mobile App');

    expect(await screen.findByRole('heading', { name: 'Flags' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Project: mobile-app' })).toBeTruthy();
    expect(api.projects.get('mobile-app')?.name).toBe('Mobile App');
  });

  it('checks the key and the name before calling the API', async () => {
    const api = orgWithArchived();
    const create = vi.spyOn(api, 'createProject');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);
    const dialog = await openCreate();

    submitCreate(dialog, ' ', '-bad key');

    expect(await within(dialog).findByText('Enter a name.')).toBeTruthy();
    expect(within(dialog).getByText(/^Start with a letter or digit/)).toBeTruthy();
    expect(within(dialog).getByRole('textbox', { name: 'Key' }).getAttribute('aria-invalid')).toBe(
      'true',
    );
    expect(create).not.toHaveBeenCalled();
  });

  it('shows a duplicate key beside the key, archived projects included', async () => {
    renderConsole(orgWithArchived(), `/orgs/${FAKE_ORG_ID}`);
    const dialog = await openCreate();

    submitCreate(dialog, 'Another', 'old');

    expect(
      await within(dialog).findByText(
        'A project with this key already exists. It may be archived.',
      ),
    ).toBeTruthy();
    expect(within(dialog).getAllByRole('alert')).toHaveLength(1);
  });

  it('shows the errors the API gives per field', async () => {
    const api = orgWithArchived();
    vi.spyOn(api, 'createProject').mockRejectedValue(
      new ApiError({
        status: 422,
        statusText: 'Unprocessable Entity',
        body: {
          success: false,
          status: 422,
          message: 'The request is invalid.',
          request_id: 'req-fake',
          details: [{ field: 'description', message: 'That description is refused.' }],
        },
        url: 'fake',
        method: 'POST',
      }),
    );
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);
    const dialog = await openCreate();

    submitCreate(dialog, 'Another');

    expect(await within(dialog).findByText('That description is refused.')).toBeTruthy();
    expect(within(dialog).queryByText('The request is invalid.')).toBeNull();
  });

  it("shows a plan limit in the API's own words", async () => {
    const api = orgWithArchived();
    const message = 'The Free plan allows 1 project. Upgrade to add more.';
    vi.spyOn(api, 'createProject').mockRejectedValue(
      new ApiError({
        status: 402,
        statusText: 'Payment Required',
        body: { success: false, status: 402, message, request_id: 'req-fake' },
        url: 'fake',
        method: 'POST',
      }),
    );
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);
    const dialog = await openCreate();

    submitCreate(dialog, 'Another');

    expect((await within(dialog).findByRole('alert')).textContent).toBe(message);
  });

  it('links to billing when the subscription lapsed', async () => {
    const api = orgWithArchived();
    api.lapsed = true;
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);
    const dialog = await openCreate();

    submitCreate(dialog, 'Another');

    expect(await within(dialog).findByRole('link', { name: 'Update billing' })).toBeTruthy();
  });

  it('is not offered to members who may only read', async () => {
    renderConsole(orgWithArchived('viewer'), `/orgs/${FAKE_ORG_ID}`);

    await openArchived();

    expect(await screen.findByText('Old site')).toBeTruthy();
    expect(await screen.findByRole('button', { name: 'Organization: Acme' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'New project' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Restore Old site' })).toBeNull();
  });
});

describe('restoring a project', () => {
  it('moves it from the archived list back to the live one', async () => {
    const api = orgWithArchived();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);
    expect(await screen.findByRole('link', { name: 'Web app' })).toBeTruthy();
    expect(screen.queryByText('Old site')).toBeNull();

    await openArchived();
    expect(screen.queryByText('Web app')).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: 'Restore Old site' }));

    const notice = await screen.findByText('Old site was restored.');
    expect(document.activeElement).toBe(notice);
    expect(await screen.findByText('This organization has no archived projects.')).toBeTruthy();
    fireEvent.mouseDown(screen.getByRole('tab', { name: 'Active' }), { button: 0 });
    expect(await screen.findByRole('link', { name: 'Old site' })).toBeTruthy();
  });

  it('finds an archived project behind pages of live ones', async () => {
    const api = orgWithArchived();
    api.pageSize = 1;
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);

    await openArchived();

    expect(await screen.findByText('Old site')).toBeTruthy();
  });

  it('says nothing is archived only after the last page', async () => {
    stubIntersectionObserver();
    const api = paged();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);
    await openArchived();
    await waitFor(() => {
      expect(screen.queryByRole('status', { name: 'Loading archived projects' })).toBeNull();
    });
    expect(screen.queryByText('This organization has no archived projects.')).toBeNull();

    await scrollToListEnd();

    expect(await screen.findByText('This organization has no archived projects.')).toBeTruthy();
  });

  it('says why a restore was refused and keeps the project listed', async () => {
    const api = orgWithArchived();
    api.lapsed = true;
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);

    await openArchived();
    fireEvent.click(await screen.findByRole('button', { name: 'Restore Old site' }));

    expect((await screen.findByRole('alert')).textContent).toMatch(/subscription has lapsed/);
    expect(screen.getByRole('link', { name: 'Update billing' })).toBeTruthy();
    expect(await screen.findByText('Old site')).toBeTruthy();
  });
});

describe('accessibility', () => {
  it('has no axe violations on either tab or in the dialog', async () => {
    renderConsole(orgWithArchived(), `/orgs/${FAKE_ORG_ID}`);
    const options = { rules: { 'color-contrast': { enabled: false } } };
    await screen.findByRole('link', { name: 'Web app' });
    expect((await axe.run(document.body, options)).violations).toEqual([]);

    await openArchived();
    await screen.findByRole('button', { name: 'Restore Old site' });
    expect((await axe.run(document.body, options)).violations).toEqual([]);

    const dialog = await openCreate();
    expect((await axe.run(dialog, options)).violations).toEqual([]);
  });
});

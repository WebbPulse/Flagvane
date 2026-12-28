/**
 * Tests for the console shell's header.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { FAKE_ORG_ID, FakeFlagvaneApi, fakeOrg, fakeProject } from '../testing/fake-api';
import { renderConsole } from '../testing/render';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
  localStorage.clear();
  document.documentElement.removeAttribute('data-theme');
});

/**
 * Builds an API with one org holding two projects.
 *
 * @returns The API.
 */
function seeded(): FakeFlagvaneApi {
  return new FakeFlagvaneApi()
    .seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme'))
    .seed(fakeProject('web', 'Web app'), [], [])
    .seed(fakeProject('mobile', 'Mobile app'), [], []);
}

/** An id for a second org. */
const OTHER_ORG_ID = FAKE_ORG_ID.replace(/.$/, FAKE_ORG_ID.endsWith('0') ? '1' : '0');

/**
 * Opens one of the header's menus.
 *
 * @param name - The menu button's name.
 */
async function openMenu(name: string): Promise<void> {
  const trigger = await within(header()).findByRole('button', { name });
  fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false });
}

/**
 * Finds the header.
 *
 * @returns The header element.
 */
function header(): HTMLElement {
  return screen.getByRole('banner');
}

describe('Layout', () => {
  it('names the current org and project in the header', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web`);

    expect(
      await within(header()).findByRole('button', { name: 'Organization: Acme' }),
    ).toBeTruthy();
    expect(within(header()).getByRole('button', { name: 'Project: web' })).toBeTruthy();
  });

  it('links to the flags only inside a project', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}`);

    const nav = await screen.findByRole('navigation', { name: 'Console' });
    expect(within(nav).queryByRole('link', { name: 'Flags' })).toBeNull();
    expect(within(nav).getByRole('link', { name: 'Billing' })).toBeTruthy();
  });

  it('switches to another project from the header', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web`);

    const trigger = await within(header()).findByRole('button', { name: 'Project: web' });
    fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false });
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Mobile app' }));

    expect(await within(header()).findByRole('button', { name: 'Project: mobile' })).toBeTruthy();
  });

  it('offers the projects behind the first page too', async () => {
    const api = seeded();
    api.pageSize = 1;
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    const trigger = await within(header()).findByRole('button', { name: 'Project: web' });
    fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false });

    expect(await screen.findByRole('menuitem', { name: 'Web app' })).toBeTruthy();
    expect(await screen.findByRole('menuitem', { name: 'Mobile app' })).toBeTruthy();
  });

  it('shows no switchers or navigation before an org is open', async () => {
    renderConsole(seeded(), '/');

    await screen.findByRole('heading', { name: 'Choose an organization' });
    expect(screen.queryByRole('navigation', { name: 'Console' })).toBeNull();
    expect(within(header()).getByRole('button', { name: 'Sign out' })).toBeTruthy();
  });

  it('marks the open section as the current page', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web/settings`);

    const nav = await screen.findByRole('navigation', { name: 'Console' });
    const current = within(nav)
      .getAllByRole('link')
      .filter((link) => link.getAttribute('aria-current') === 'page');
    expect(current.map((link) => link.textContent)).toEqual(['Settings']);
  });

  it('keeps the section when switching project', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web/settings`);

    await openMenu('Project: web');
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Mobile app' }));

    expect(await screen.findByRole('button', { name: 'Project: mobile' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Settings' }).getAttribute('aria-current')).toBe(
      'page',
    );
  });

  it('keeps the section when switching org', async () => {
    const api = seeded().seedOrgs(fakeOrg(OTHER_ORG_ID, 'Globex'));
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/billing`);

    await openMenu('Organization: Acme');
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Globex' }));

    expect(await screen.findByRole('button', { name: 'Organization: Globex' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Billing' }).getAttribute('aria-current')).toBe('page');
  });

  it('counts the projects in the switcher once all are read', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web`);

    await openMenu('Project: web');

    expect(await screen.findByText('Projects: 2')).toBeTruthy();
  });

  it('says why the projects could not be read', async () => {
    const api = seeded();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/billing`);
    vi.spyOn(api, 'listProjects').mockRejectedValue(new TypeError());

    await openMenu('Choose a project');

    expect(
      await screen.findByRole('menuitem', { name: 'The projects could not be loaded.' }),
    ).toBeTruthy();
  });

  it('shows no org name while the orgs load', async () => {
    const api = seeded();
    api.orgListPending = true;
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    const trigger = await within(header()).findByRole('button', { name: 'Organization' });
    expect(trigger.getAttribute('aria-busy')).toBe('true');
    expect(trigger.textContent).toBe('');
  });

  it('offers every section, grouped, in the phone menu', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web`);

    await openMenu('Sections: Flags');

    const menu = await screen.findByRole('menu', { name: 'Sections' });
    expect(within(menu).getByText('Project')).toBeTruthy();
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Members' }));
    expect(await screen.findByRole('button', { name: 'Sections: Members' })).toBeTruthy();
  });

  it('switches between light and dark', async () => {
    renderConsole(seeded(), '/');

    fireEvent.click(await within(header()).findByRole('button', { name: /dark/i }));

    expect(document.documentElement.dataset['theme']).toBe('dark');
    expect(within(header()).getByRole('button', { name: /light/i })).toBeTruthy();
  });

  it('has no axe violations, closed or with a menu open', async () => {
    const options = { rules: { 'color-contrast': { enabled: false } } };
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web`);
    await within(header()).findByRole('button', { name: 'Organization: Acme' });
    expect((await axe.run(header(), options)).violations).toEqual([]);

    await openMenu('Project: web');
    await screen.findByRole('menuitem', { name: 'Mobile app' });
    expect((await axe.run(screen.getByRole('menu'), options)).violations).toEqual([]);
  });
});

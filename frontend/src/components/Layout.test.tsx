/**
 * Tests for the console shell's header.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { FAKE_ORG_ID, FakeFlagvaneApi, fakeOrg, fakeProject } from '../testing/fake-api';
import { renderConsole } from '../testing/render';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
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

  it('shows no switchers or navigation before an org is open', async () => {
    renderConsole(seeded(), '/');

    await screen.findByRole('heading', { name: 'Choose an organization' });
    expect(screen.queryByRole('navigation', { name: 'Console' })).toBeNull();
    expect(within(header()).getByRole('button', { name: 'Sign out' })).toBeTruthy();
  });
});

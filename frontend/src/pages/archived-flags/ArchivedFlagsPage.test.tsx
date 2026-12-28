/**
 * Tests for the archived flags page: listing, restoring, version conflicts,
 * the empty state and read-only access.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import type { OrgRole } from '@webbpulse/tenancy';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { Flag } from '../../api/schemas';
import { projectPath } from '../../routes';
import {
  FAKE_ORG_ID,
  FakeFlagvaneApi,
  fakeEnvironment,
  fakeFlag,
  fakeOrg,
  fakeProject,
} from '../../testing/fake-api';
import { renderConsole } from '../../testing/render';
import { consoleNav } from '../registry';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

/** The seeded project's flag list. */
const LIST_PATH = projectPath(FAKE_ORG_ID, 'web');

/** The archived flags page of the seeded project. */
const PATH = `${LIST_PATH}/flags/archived`;

/**
 * Builds an archived flag of the seeded project.
 *
 * @param key - The flag key.
 * @param name - The flag name.
 * @returns The flag.
 */
function archivedFlag(key: string, name: string): Flag {
  return {
    ...fakeFlag('web', key, name),
    archived: true,
    version: 2,
    updated_at: '2026-11-05T12:00:00Z',
  };
}

/**
 * Builds an org whose project holds one live flag and some archived ones.
 *
 * @param archived - The archived flags.
 * @param role - The signed-in user's role.
 * @returns The API.
 */
function orgWithArchived(archived: Flag[], role: OrgRole = 'member'): FakeFlagvaneApi {
  return new FakeFlagvaneApi()
    .seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', role))
    .seed(
      fakeProject('web', 'Web app'),
      [fakeEnvironment('web', 'staging', 'Staging')],
      [fakeFlag('web', 'live', 'Live flag'), ...archived],
    );
}

describe('listing', () => {
  it('shows each archived flag with its key and archived date, and no live flag', async () => {
    renderConsole(orgWithArchived([archivedFlag('old-banner', 'Old banner')]), PATH);

    expect(await screen.findByText('Old banner')).toBeTruthy();
    expect(screen.getByText('old-banner')).toBeTruthy();
    expect(document.querySelector('time')?.dateTime).toBe('2026-11-05T12:00:00Z');
    expect(screen.getByText('Archived flags: 1')).toBeTruthy();
    expect(screen.queryByText('Live flag')).toBeNull();
  });

  it('counts every flag once all pages are read', async () => {
    const api = orgWithArchived([
      archivedFlag('a', 'Flag A'),
      archivedFlag('b', 'Flag B'),
      archivedFlag('c', 'Flag C'),
    ]);
    api.pageSize = 2;
    renderConsole(api, PATH);

    expect(await screen.findByText('Archived flags: 3')).toBeTruthy();
    expect(screen.getAllByRole('button', { name: /^Restore / })).toHaveLength(3);
  });

  it('reads on past empty pages to the archived flags behind them', async () => {
    const api = orgWithArchived([]);
    const pages = [
      { items: [], cursor: 'one' },
      { items: [], cursor: 'two' },
      { items: [archivedFlag('old', 'Old banner')], cursor: null },
    ];
    const list = vi.spyOn(api, 'listFlags').mockImplementation(async () => {
      const page = pages.shift();
      await new Promise((resolve) => setTimeout(resolve, 1));
      return page ?? { items: [], cursor: null };
    });
    renderConsole(api, PATH);

    expect(await screen.findByText('Old banner')).toBeTruthy();
    expect(list.mock.calls.map(([, , options]) => options?.cursor)).toEqual([
      undefined,
      'one',
      'two',
    ]);
    expect(screen.queryByText('This project has no archived flags.')).toBeNull();
  });

  it('shows a skeleton and no count while loading', async () => {
    const api = orgWithArchived([]);
    vi.spyOn(api, 'listFlags').mockReturnValue(new Promise(() => undefined));
    renderConsole(api, PATH);

    expect(await screen.findByRole('status', { name: 'Loading archived flags' })).toBeTruthy();
    expect(screen.queryByText(/^Archived flags: /)).toBeNull();
    expect(screen.queryByText('This project has no archived flags.')).toBeNull();
  });

  it('says when nothing is archived', async () => {
    renderConsole(orgWithArchived([]), PATH);

    expect(await screen.findByText('This project has no archived flags.')).toBeTruthy();
    expect(screen.queryByRole('table')).toBeNull();
  });

  it('offers a retry when the list cannot be loaded', async () => {
    const api = orgWithArchived([archivedFlag('old-banner', 'Old banner')]);
    vi.spyOn(api, 'listFlags').mockRejectedValueOnce(new Error('offline'));
    renderConsole(api, PATH);

    fireEvent.click(await screen.findByRole('button', { name: /try again|retry/i }));

    expect(await screen.findByText('Old banner')).toBeTruthy();
  });
});

describe('restoring', () => {
  it('restores the flag, says so and puts it back in the flag list', async () => {
    const api = orgWithArchived([archivedFlag('old-banner', 'Old banner')]);
    renderConsole(api, PATH);

    fireEvent.click(await screen.findByRole('button', { name: 'Restore Old banner' }));

    expect(await screen.findByText('Old banner was restored.')).toBeTruthy();
    expect(await screen.findByText('This project has no archived flags.')).toBeTruthy();
    expect(api.flags.get('web/old-banner')).toMatchObject({ archived: false, version: 3 });
    expect(document.activeElement).toBe(screen.getByRole('group', { name: 'Archived flag list' }));

    fireEvent.click(screen.getByRole('link', { name: 'Flags' }));
    expect(await screen.findByRole('link', { name: 'Old banner' })).toBeTruthy();
  });

  it('reloads the list instead of restoring a flag someone else changed', async () => {
    const api = orgWithArchived([archivedFlag('old-banner', 'Old banner')]);
    renderConsole(api, PATH);
    const button = await screen.findByRole('button', { name: 'Restore Old banner' });
    api.flags.set('web/old-banner', {
      ...archivedFlag('old-banner', 'Renamed elsewhere'),
      version: 4,
    });

    fireEvent.click(button);

    expect((await screen.findByRole('alert')).textContent).toMatch(/it was not restored/);
    fireEvent.click(await screen.findByRole('button', { name: 'Restore Renamed elsewhere' }));
    await waitFor(() => {
      expect(api.flags.get('web/old-banner')).toMatchObject({ archived: false, version: 5 });
    });
    await waitFor(() => {
      expect(screen.queryByRole('alert')).toBeNull();
    });
  });

  it('shows why a restore was refused, with the way to billing when it lapsed', async () => {
    const api = orgWithArchived([archivedFlag('old-banner', 'Old banner')]);
    api.lapsed = true;
    renderConsole(api, PATH);

    fireEvent.click(await screen.findByRole('button', { name: 'Restore Old banner' }));

    expect(await screen.findByText(/subscription has lapsed, so it is read-only/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Update billing' })).toBeTruthy();
    expect(api.flags.get('web/old-banner')?.archived).toBe(true);
  });

  it('offers no restore to a viewer', async () => {
    renderConsole(orgWithArchived([archivedFlag('old-banner', 'Old banner')], 'viewer'), PATH);

    expect(await screen.findByText('Old banner')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Restore Old banner' })).toBeNull();
  });
});

describe('the page', () => {
  it('has no axe violations, with or without flags', async () => {
    const options = { rules: { 'color-contrast': { enabled: false } } };
    renderConsole(orgWithArchived([archivedFlag('old-banner', 'Old banner')]), PATH);
    await screen.findByRole('button', { name: 'Restore Old banner' });
    expect((await axe.run(document.body, options)).violations).toEqual([]);

    cleanup();
    clearPolledQueryCache();
    renderConsole(orgWithArchived([]), PATH);
    await screen.findByText('This project has no archived flags.');
    expect((await axe.run(document.body, options)).violations).toEqual([]);
  });

  it('declares its link under Flags', () => {
    expect(consoleNav('project')).toContainEqual({
      label: 'Archived flags',
      section: 'Flags',
      order: 20,
      pattern: '/orgs/:org/projects/:project/flags/archived',
    });
  });
});

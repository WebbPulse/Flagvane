/**
 * Tests for the SDK keys page: listing per environment, creating a key and
 * showing its secret once, and revoking.
 */

import { clearPolledQueryCache, getPolledQueryData } from '@webbpulse/api-client/react';
import type { OrgRole } from '@webbpulse/tenancy';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { queryKeys } from '../../api/query-keys';
import type { MintedSdkKey, SdkKey } from '../../api/schemas';
import { projectPath } from '../../routes';
import {
  FAKE_CLIENT_SDK_SECRET,
  FAKE_ORG_ID,
  FAKE_SERVER_SDK_SECRET,
  FakeFlagvaneApi,
  fakeEnvironment,
  fakeOrg,
  fakeProject,
  fakeSdkKey,
} from '../../testing/fake-api';
import {
  scrollToListEnd,
  stubIntersectionObserver,
} from '../../testing/fake-intersection-observer';
import { renderConsole } from '../../testing/render';
import { consoleNav } from '../registry';

beforeAll(() => {
  Element.prototype.scrollIntoView = () => undefined;
});

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  Reflect.deleteProperty(navigator, 'clipboard');
});

/** The SDK keys page of the seeded project. */
const PATH = `${projectPath(FAKE_ORG_ID, 'web')}/sdk-keys`;

/** A live key of the staging environment. */
const BACKEND = fakeSdkKey('web', 'staging', 'a'.repeat(32));

/** A revoked key of the staging environment. */
const RETIRED: SdkKey = {
  ...fakeSdkKey('web', 'staging', 'b'.repeat(32), 'client', 'Retired'),
  revoked_at: '2026-02-01T00:00:00Z',
};

/** A key of the production environment. */
const LIVE = fakeSdkKey('web', 'production', 'c'.repeat(32), 'server', 'Live backend');

/**
 * Builds an org whose project has a staging and a production environment.
 *
 * @param keys - The project's SDK keys.
 * @param role - The signed-in user's role.
 * @returns The API.
 */
function orgWith(keys: SdkKey[], role: OrgRole = 'member'): FakeFlagvaneApi {
  const api = new FakeFlagvaneApi()
    .seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', role))
    .seed(
      fakeProject('web', 'Web app'),
      [
        fakeEnvironment('web', 'staging', 'Staging'),
        fakeEnvironment('web', 'production', 'Production'),
      ],
      [],
    );
  for (const key of keys) {
    api.sdkKeys.set(`${key.project_key}/${key.environment_key}/${key.id}`, key);
  }
  return api;
}

/**
 * Chooses an option of a select.
 *
 * @param select - The select's trigger.
 * @param option - The option's label.
 */
async function choose(select: HTMLElement, option: string): Promise<void> {
  select.focus();
  fireEvent.keyDown(select, { key: 'ArrowDown' });
  fireEvent.keyDown(await screen.findByRole('option', { name: option }), { key: 'Enter' });
}

/**
 * Opens the create dialog and names the key.
 *
 * @param name - The key's name.
 * @returns The dialog.
 */
async function startKey(name: string): Promise<HTMLElement> {
  fireEvent.click(await screen.findByRole('button', { name: 'New SDK key' }));
  const dialog = await screen.findByRole('dialog', { name: 'New SDK key' });
  fireEvent.change(within(dialog).getByRole('textbox', { name: /^Name/ }), {
    target: { value: name },
  });
  return dialog;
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

/**
 * Collects what the browser's storage and address hold.
 *
 * @returns The contents as one string.
 */
function browserState(): string {
  return JSON.stringify([{ ...localStorage }, { ...sessionStorage }, location.href, history.state]);
}

describe('listing', () => {
  it('lists the keys of the first environment, revoked ones included', async () => {
    renderConsole(orgWith([BACKEND, RETIRED, LIVE]), PATH);

    expect(await screen.findByText('SDK keys: 2')).toBeTruthy();
    const live = screen.getByRole('row', { name: /Backend/ });
    expect(live.textContent).toContain('Server');
    expect(live.textContent).toContain('Active');
    const retired = screen.getByRole('row', { name: /Retired/ });
    expect(retired.textContent).toContain('Client');
    expect(retired.textContent).toContain('Revoked');
    expect(within(retired).queryByRole('button')).toBeNull();
    expect(screen.queryByText('Live backend')).toBeNull();
  });

  it('lists another environment once picked, or named in the address', async () => {
    renderConsole(orgWith([BACKEND, LIVE]), PATH);
    await screen.findByRole('row', { name: /Backend/ });

    await choose(screen.getByRole('combobox', { name: 'Environment' }), 'Production');
    expect(await screen.findByText('Live backend')).toBeTruthy();
    cleanup();

    renderConsole(orgWith([BACKEND, LIVE]), `${PATH}?environment=production`);
    expect(await screen.findByText('Live backend')).toBeTruthy();
  });

  it('reads the next page at the end of the list, and offers every environment', async () => {
    stubIntersectionObserver();
    const api = orgWith([BACKEND, RETIRED]);
    api.pageSize = 1;
    renderConsole(api, PATH);

    expect(await screen.findByText('SDK keys: 1+')).toBeTruthy();
    await scrollToListEnd();
    expect(await screen.findByText('SDK keys: 2')).toBeTruthy();

    const picker = screen.getByRole('combobox', { name: 'Environment' });
    fireEvent.keyDown(picker, { key: 'ArrowDown' });
    expect(await screen.findByRole('option', { name: 'Production' })).toBeTruthy();
  });

  it('shows a skeleton and no count while loading', async () => {
    const api = orgWith([]);
    vi.spyOn(api, 'listSdkKeys').mockReturnValue(new Promise(() => undefined));
    renderConsole(api, PATH);

    expect(await screen.findByRole('status', { name: 'Loading SDK keys' })).toBeTruthy();
    expect(screen.queryByText(/^SDK keys: /)).toBeNull();
  });

  it('says when an environment has none', async () => {
    renderConsole(orgWith([]), PATH);

    expect(await screen.findByText('Staging has no SDK keys.')).toBeTruthy();
  });

  it('points to the environments page when the project has none', async () => {
    const api = new FakeFlagvaneApi()
      .seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', 'member'))
      .seed(fakeProject('web', 'Web app'), [], []);
    renderConsole(api, PATH);

    const link = await screen.findByRole('link', { name: 'Go to environments' });
    expect(link.getAttribute('href')).toBe(`${projectPath(FAKE_ORG_ID, 'web')}/environments`);
    expect(screen.queryByRole('button', { name: 'New SDK key' })).toBeNull();
  });

  it.each(['listEnvironments', 'listSdkKeys'] as const)(
    'offers a retry when %s fails',
    async (read) => {
      const api = orgWith([BACKEND]);
      vi.spyOn(api, read).mockRejectedValueOnce(new Error('offline'));
      renderConsole(api, PATH);

      fireEvent.click(await screen.findByRole('button', { name: /try again|retry/i }));

      expect(await screen.findByRole('row', { name: /Backend/ })).toBeTruthy();
    },
  );

  it('offers a viewer no changes', async () => {
    renderConsole(orgWith([BACKEND], 'viewer'), PATH);

    expect(await screen.findByRole('row', { name: /Backend/ })).toBeTruthy();
    expect(await screen.findByText(/can view SDK keys but not change them/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'New SDK key' })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Revoke/ })).toBeNull();
  });
});

describe('creating', () => {
  it('shows the secret once, and keeps it nowhere after the dialog closes', async () => {
    const logs = (['log', 'info', 'warn', 'error', 'debug'] as const).map((level) =>
      vi.spyOn(console, level),
    );
    const api = orgWith([]);
    renderConsole(api, PATH);

    press(await startKey('Checkout'), 'Create key');

    const shown = await screen.findByRole('dialog', { name: 'Checkout was created' });
    expect(within(shown).getByText(FAKE_SERVER_SDK_SECRET)).toBeTruthy();
    expect(within(shown).getByRole('alert').textContent).toMatch(/will not be shown again/);
    expect(browserState()).not.toContain(FAKE_SERVER_SDK_SECRET);
    press(shown, 'Done');

    expect(await screen.findByRole('row', { name: /Checkout/ })).toBeTruthy();
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.documentElement.outerHTML).not.toContain(FAKE_SERVER_SDK_SECRET);
    expect(browserState()).not.toContain(FAKE_SERVER_SDK_SECRET);
    expect(JSON.stringify(logs.map((log) => log.mock.calls))).not.toContain(FAKE_SERVER_SDK_SECRET);

    fireEvent.click(screen.getByRole('button', { name: 'New SDK key' }));
    const reopened = await screen.findByRole('dialog', { name: 'New SDK key' });
    expect(reopened.outerHTML).not.toContain(FAKE_SERVER_SDK_SECRET);
  });

  it('leaves the new key in the query cache without its secret', async () => {
    renderConsole(orgWith([]), PATH);

    press(await startKey('Checkout'), 'Create key');
    press(await screen.findByRole('dialog', { name: 'Checkout was created' }), 'Done');
    await screen.findByRole('row', { name: /Checkout/ });

    const cached = JSON.stringify(
      getPolledQueryData(queryKeys.sdkKeys(FAKE_ORG_ID, 'web', 'staging')),
    );
    expect(cached).toContain('Checkout');
    expect(cached).not.toContain(FAKE_SERVER_SDK_SECRET);
  });

  it('copies the secret', async () => {
    const writeText = vi.fn<(text: string) => Promise<void>>().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    renderConsole(orgWith([]), PATH);

    press(await startKey('Checkout'), 'Create key');
    press(await screen.findByRole('dialog', { name: 'Checkout was created' }), 'Copy key');

    await waitFor(() => {
      expect(writeText).toHaveBeenCalledExactlyOnceWith(FAKE_SERVER_SDK_SECRET);
    });
  });

  it('keeps the secret on screen through Escape', async () => {
    renderConsole(orgWith([]), PATH);

    press(await startKey('Checkout'), 'Create key');
    const shown = await screen.findByRole('dialog', { name: 'Checkout was created' });
    fireEvent.keyDown(shown, { key: 'Escape' });

    expect(within(shown).getByText(FAKE_SERVER_SDK_SECRET)).toBeTruthy();
    expect(within(shown).queryByRole('button', { name: 'Close' })).toBeNull();
  });

  it('cannot be closed while the key is being created', async () => {
    const api = orgWith([]);
    let settle: (minted: MintedSdkKey) => void = () => undefined;
    vi.spyOn(api, 'mintSdkKey').mockReturnValue(
      new Promise((resolve) => {
        settle = resolve;
      }),
    );
    renderConsole(api, PATH);

    const dialog = await startKey('Checkout');
    press(dialog, 'Create key');
    fireEvent.keyDown(dialog, { key: 'Escape' });
    settle({ sdk_key: { ...BACKEND, name: 'Checkout' }, secret: FAKE_SERVER_SDK_SECRET });

    expect(await screen.findByText(FAKE_SERVER_SDK_SECRET)).toBeTruthy();
  });

  it('creates a client key in another environment, explains it, and lists it there', async () => {
    const api = orgWith([]);
    renderConsole(api, PATH);

    const dialog = await startKey('Storefront');
    await choose(within(dialog).getByRole('combobox', { name: /^Environment/ }), 'Production');
    await choose(within(dialog).getByRole('combobox', { name: /^Kind/ }), 'Client');
    expect(within(dialog).getByText(/Only reads client-side flags/)).toBeTruthy();
    press(dialog, 'Create key');

    const shown = await screen.findByRole('dialog', { name: 'Storefront was created' });
    expect(within(shown).getByText(FAKE_CLIENT_SDK_SECRET)).toBeTruthy();
    press(shown, 'Done');
    expect(await screen.findByRole('row', { name: /Storefront/ })).toBeTruthy();
    expect([...api.sdkKeys.values()]).toMatchObject([
      { name: 'Storefront', kind: 'client', environment_key: 'production' },
    ]);
  });

  it('refuses a missing name without calling the API', async () => {
    const api = orgWith([]);
    const mint = vi.spyOn(api, 'mintSdkKey');
    renderConsole(api, PATH);

    const dialog = await startKey('');
    press(dialog, 'Create key');

    expect(
      within(dialog).getByRole('textbox', { name: /^Name/ }).getAttribute('aria-invalid'),
    ).toBe('true');
    expect(mint).not.toHaveBeenCalled();
  });

  it('shows the way to billing when the subscription lapsed', async () => {
    const api = orgWith([]);
    api.lapsed = true;
    renderConsole(api, PATH);

    const dialog = await startKey('Checkout');
    press(dialog, 'Create key');

    expect(await within(dialog).findByRole('link', { name: 'Update billing' })).toBeTruthy();
  });
});

describe('revoking', () => {
  /**
   * Opens the confirmation revoking a key.
   *
   * @param name - The key's name.
   * @returns The confirmation.
   */
  async function startRevoking(name: string): Promise<HTMLElement> {
    fireEvent.click(await screen.findByRole('button', { name: new RegExp(`^Revoke ${name}`) }));
    return screen.findByRole('dialog', { name: `Revoke ${name}?` });
  }

  it.each([false, true])(
    'revokes a key once confirmed and keeps it listed, with the org lapsed: %s',
    async (lapsed) => {
      const api = orgWith([BACKEND]);
      api.lapsed = lapsed;
      renderConsole(api, PATH);

      const dialog = await startRevoking('Backend');
      expect(dialog.textContent).toMatch(/cannot be restored/);
      expect(api.sdkKeys.get(`web/staging/${BACKEND.id}`)?.revoked_at).toBeNull();
      press(dialog, 'Revoke');

      expect(await screen.findByText('Backend was revoked.')).toBeTruthy();
      await waitFor(() => {
        expect(screen.getByRole('row', { name: /Backend/ }).textContent).toContain('Revoked');
      });
      expect(screen.queryByRole('button', { name: /^Revoke/ })).toBeNull();
      expect(api.sdkKeys.get(`web/staging/${BACKEND.id}`)?.revoked_at).not.toBeNull();
      await waitFor(() => {
        expect(document.activeElement).toBe(screen.getByRole('group', { name: 'SDK key list' }));
      });
    },
  );

  it('says when the key serves production', async () => {
    renderConsole(orgWith([LIVE]), `${PATH}?environment=production`);

    expect((await startRevoking('Live backend')).textContent).toMatch(/production environment/);
  });

  it('says when a key could not be revoked, and leaves it active', async () => {
    const api = orgWith([BACKEND]);
    vi.spyOn(api, 'revokeSdkKey').mockRejectedValue(new Error('offline'));
    renderConsole(api, PATH);

    press(await startRevoking('Backend'), 'Revoke');

    expect(await screen.findByRole('alert')).toBeTruthy();
    expect((await screen.findByRole('row', { name: /Backend/ })).textContent).toContain('Active');
  });
});

describe('the page', () => {
  it('has no axe violations, with the form or the secret open', async () => {
    const options = { rules: { 'color-contrast': { enabled: false } } };
    renderConsole(orgWith([BACKEND, RETIRED]), PATH);
    await screen.findByRole('row', { name: /Backend/ });
    expect((await axe.run(document.body, options)).violations).toEqual([]);

    const dialog = await startKey('Checkout');
    expect((await axe.run(dialog, options)).violations).toEqual([]);

    press(dialog, 'Create key');
    const shown = await screen.findByRole('dialog', { name: 'Checkout was created' });
    expect((await axe.run(shown, options)).violations).toEqual([]);
  });

  it('declares its link under Project', () => {
    expect(consoleNav('project')).toContainEqual({
      label: 'SDK keys',
      section: 'Project',
      order: 20,
      pattern: '/orgs/:org/projects/:project/sdk-keys',
    });
  });
});

/**
 * Tests for the flag list and its per-environment switches.
 */

import { DEFAULT_POLL_INTERVAL_MS, clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  FAKE_ORG_ID,
  DEFAULT_TARGETING,
  FakeFlagvaneApi,
  fakeEnvironment,
  fakeFlag,
  fakeProject,
} from '../testing/fake-api';
import { renderConsole } from '../testing/render';

afterEach(() => {
  vi.useRealTimers();
  cleanup();
  clearPolledQueryCache();
});

/**
 * Builds an API holding one project with two environments and one flag.
 *
 * @returns The API.
 */
function seeded(): FakeFlagvaneApi {
  return new FakeFlagvaneApi().seed(
    fakeProject('web', 'Web app'),
    [
      fakeEnvironment('web', 'staging', 'Staging'),
      fakeEnvironment('web', 'production', 'Production'),
    ],
    [fakeFlag('web', 'new-checkout', 'New checkout')],
  );
}

/**
 * Reads whether a switch is on.
 *
 * @param toggle - The switch.
 * @returns Whether it is checked.
 */
function isOn(toggle: HTMLElement): boolean {
  return toggle.getAttribute('aria-checked') === 'true';
}

/**
 * Finds a switch by its accessible name once it has loaded.
 *
 * @param name - The switch's label.
 * @returns The switch.
 */
async function loadedSwitch(name: string): Promise<HTMLButtonElement> {
  const toggle = await screen.findByRole<HTMLButtonElement>('switch', { name });
  await waitFor(() => {
    expect(toggle.disabled).toBe(false);
  });
  return toggle;
}

describe('FlagList', () => {
  it('lists the flags with a switch per environment', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web`);

    expect(await screen.findByRole('columnheader', { name: 'Staging' })).toBeTruthy();
    expect(screen.getByRole('columnheader', { name: 'Production' })).toBeTruthy();
    expect(isOn(await loadedSwitch('New checkout in Staging'))).toBe(false);
    expect(isOn(await loadedSwitch('New checkout in Production'))).toBe(false);
  });

  it('turns a flag on in production only once the change is confirmed', async () => {
    const api = seeded();
    const put = vi.spyOn(api, 'putFlagEnvironment');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await loadedSwitch('New checkout in Production'));

    const dialog = await screen.findByRole('dialog', {
      name: 'Turn on New checkout in Production?',
    });
    expect(put).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Turn on' }));

    await waitFor(() => {
      expect(isOn(screen.getByRole('switch', { name: 'New checkout in Production' }))).toBe(true);
    });
    expect(put).toHaveBeenCalledWith(FAKE_ORG_ID, 'web', 'new-checkout', 'production', {
      version: 0,
      on: true,
      targeting: DEFAULT_TARGETING,
    });
    expect(isOn(screen.getByRole('switch', { name: 'New checkout in Staging' }))).toBe(false);
  });

  it('leaves a production flag alone when the change is cancelled', async () => {
    const api = seeded();
    const put = vi.spyOn(api, 'putFlagEnvironment');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await loadedSwitch('New checkout in Production'));
    const dialog = await screen.findByRole('dialog', {
      name: 'Turn on New checkout in Production?',
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(put).not.toHaveBeenCalled();
    expect(isOn(screen.getByRole('switch', { name: 'New checkout in Production' }))).toBe(false);
  });

  it('turns a staging flag on without asking', async () => {
    const api = seeded();
    const put = vi.spyOn(api, 'putFlagEnvironment');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await loadedSwitch('New checkout in Staging'));

    await waitFor(() => {
      expect(put).toHaveBeenCalledTimes(1);
    });
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('labels each switch On or Off in text as well as by its state', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web`);

    const toggle = await loadedSwitch('New checkout in Staging');
    const label = toggle.parentElement;
    expect(label?.textContent).toBe('Off');
    expect(toggle.getAttribute('aria-checked')).toBe('false');

    fireEvent.click(toggle);

    await waitFor(() => {
      expect(label?.textContent).toBe('On');
    });
    expect(
      screen.getByRole('switch', { name: 'New checkout in Staging' }).getAttribute('aria-checked'),
    ).toBe('true');
  });

  it('shows the flag kind by its display name', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web`);

    expect(await screen.findByRole('cell', { name: 'Boolean' })).toBeTruthy();
  });

  it('shows each flag key under its name', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web`);

    expect(await screen.findByText('new-checkout')).toBeTruthy();
  });

  it('turns an on flag off', async () => {
    const api = seeded();
    await api.putFlagEnvironment(FAKE_ORG_ID, 'web', 'new-checkout', 'staging', {
      version: 0,
      on: true,
      targeting: DEFAULT_TARGETING,
    });
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    const toggle = await loadedSwitch('New checkout in Staging');
    expect(isOn(toggle)).toBe(true);
    fireEvent.click(toggle);

    await waitFor(() => {
      expect(api.configs.get('web/new-checkout/staging')?.on).toBe(false);
    });
  });

  it('shows the error and leaves the switch alone when the change is refused', async () => {
    const api = seeded();
    vi.spyOn(api, 'putFlagEnvironment').mockRejectedValue(new Error('boom'));
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await loadedSwitch('New checkout in Staging'));

    expect((await screen.findByRole('alert')).textContent).toBe(
      'New checkout could not be changed in Staging.',
    );
    expect(isOn(screen.getByRole('switch', { name: 'New checkout in Staging' }))).toBe(false);
  });

  it('draws page one of the flags and of the environment columns, and reads more of each on request', async () => {
    const api = new FakeFlagvaneApi().seed(
      fakeProject('web', 'Web app'),
      [
        fakeEnvironment('web', 'staging', 'Staging'),
        fakeEnvironment('web', 'production', 'Production'),
        fakeEnvironment('web', 'qa', 'QA'),
      ],
      [
        fakeFlag('web', 'new-checkout', 'New checkout'),
        fakeFlag('web', 'dark-mode', 'Dark mode'),
        fakeFlag('web', 'beta-banner', 'Beta banner'),
      ],
    );
    api.pageSize = 2;
    const listFlags = vi.spyOn(api, 'listFlags');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    expect(await screen.findByRole('link', { name: 'New checkout' })).toBeTruthy();
    expect(screen.getByRole('columnheader', { name: 'Staging' })).toBeTruthy();
    expect(screen.getByRole('columnheader', { name: 'Production' })).toBeTruthy();
    expect(screen.queryByRole('columnheader', { name: 'QA' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Dark mode' })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Beta banner' })).toBeNull();
    expect(listFlags).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'Load more environments' }));

    expect(await screen.findByRole('columnheader', { name: 'QA' })).toBeTruthy();
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Load more environments' })).toBeNull();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Load more flags' }));

    expect(await screen.findByRole('link', { name: 'Beta banner' })).toBeTruthy();
    expect(await loadedSwitch('Beta banner in QA')).toBeTruthy();
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Load more flags' })).toBeNull();
    });
  });

  it('re-reads page one of the flags and environments on the poll interval and keeps later pages', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = new FakeFlagvaneApi().seed(
      fakeProject('web', 'Web app'),
      [fakeEnvironment('web', 'staging', 'Staging')],
      [fakeFlag('web', 'new-checkout', 'New checkout'), fakeFlag('web', 'dark-mode', 'Dark mode')],
    );
    api.pageSize = 1;
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);
    fireEvent.click(await screen.findByRole('button', { name: 'Load more flags' }));
    expect(await screen.findByRole('link', { name: 'Dark mode' })).toBeTruthy();

    api.flags.set('web/new-checkout', fakeFlag('web', 'new-checkout', 'Checkout v2'));
    api.environments.set('web/staging', fakeEnvironment('web', 'staging', 'Pre-production'));
    await vi.advanceTimersByTimeAsync(DEFAULT_POLL_INTERVAL_MS);

    expect(await screen.findByRole('columnheader', { name: 'Pre-production' })).toBeTruthy();

    expect(await screen.findByRole('link', { name: 'Checkout v2' })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'New checkout' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Dark mode' })).toBeTruthy();
  });

  it('says when the project has no flags', async () => {
    const api = new FakeFlagvaneApi().seed(fakeProject('web', 'Web app'), [], []);
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    expect(await screen.findByText('This project has no flags yet.')).toBeTruthy();
  });
});

/**
 * Tests for the flag list and its per-environment switches.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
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
 * Finds a switch by its accessible name once it has loaded.
 *
 * @param name - The switch's label.
 * @returns The switch.
 */
async function loadedSwitch(name: string): Promise<HTMLInputElement> {
  const toggle = await screen.findByRole<HTMLInputElement>('switch', { name });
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
    expect((await loadedSwitch('New checkout in Staging')).checked).toBe(false);
    expect((await loadedSwitch('New checkout in Production')).checked).toBe(false);
  });

  it('turns a flag on in one environment and keeps its targeting', async () => {
    const api = seeded();
    const put = vi.spyOn(api, 'putFlagEnvironment');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await loadedSwitch('New checkout in Production'));

    await waitFor(() => {
      expect(
        screen.getByRole<HTMLInputElement>('switch', { name: 'New checkout in Production' })
          .checked,
      ).toBe(true);
    });
    expect(put).toHaveBeenCalledWith(FAKE_ORG_ID, 'web', 'new-checkout', 'production', {
      version: 0,
      on: true,
      targeting: DEFAULT_TARGETING,
    });
    expect(
      screen.getByRole<HTMLInputElement>('switch', { name: 'New checkout in Staging' }).checked,
    ).toBe(false);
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
    expect(toggle.checked).toBe(true);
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
    expect(
      screen.getByRole<HTMLInputElement>('switch', { name: 'New checkout in Staging' }).checked,
    ).toBe(false);
  });

  it('says when the project has no flags', async () => {
    const api = new FakeFlagvaneApi().seed(fakeProject('web', 'Web app'), [], []);
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    expect(await screen.findByText('This project has no flags yet.')).toBeTruthy();
  });
});

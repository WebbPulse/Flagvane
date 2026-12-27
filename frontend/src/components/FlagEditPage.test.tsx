/**
 * Tests for editing and archiving a flag.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import {
  FAKE_ORG_ID,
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
 * Builds an API holding one project with one environment and two flags.
 *
 * @returns The API.
 */
function seeded(): FakeFlagvaneApi {
  return new FakeFlagvaneApi().seed(
    fakeProject('web', 'Web app'),
    [fakeEnvironment('web', 'staging', 'Staging')],
    [fakeFlag('web', 'new-checkout', 'New checkout'), fakeFlag('web', 'dark-mode', 'Dark mode')],
  );
}

describe('FlagEditPage', () => {
  it('saves a new name and tags and returns to the list', async () => {
    const api = seeded();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web/flags/new-checkout`);

    fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'Checkout v2' } });
    fireEvent.change(screen.getByLabelText('Tags'), { target: { value: 'payments' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    expect(await screen.findByRole('link', { name: 'Checkout v2' })).toBeTruthy();
    expect(api.flags.get('web/new-checkout')).toMatchObject({
      name: 'Checkout v2',
      tags: ['payments'],
      version: 2,
    });
  });

  it('archives a flag, which drops it from the list', async () => {
    const api = seeded();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web/flags/new-checkout`);

    fireEvent.click(await screen.findByRole('button', { name: 'Archive flag' }));

    expect(await screen.findByRole('link', { name: 'Dark mode' })).toBeTruthy();
    await waitFor(() => {
      expect(screen.queryByRole('link', { name: 'New checkout' })).toBeNull();
    });
    expect(api.flags.get('web/new-checkout')?.archived).toBe(true);
  });

  it('shows the saved name in a list it was opened from', async () => {
    const api = seeded();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await screen.findByRole('link', { name: 'New checkout' }));
    fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'Checkout v2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    expect(await screen.findByRole('link', { name: 'Checkout v2' })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'New checkout' })).toBeNull();
  });

  it('drops an archived flag from a list it was opened from', async () => {
    const api = seeded();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await screen.findByRole('link', { name: 'New checkout' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Archive flag' }));

    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Archive flag' })).toBeNull();
    });
    expect(await screen.findByRole('link', { name: 'Dark mode' })).toBeTruthy();
    await waitFor(() => {
      expect(screen.queryByRole('link', { name: 'New checkout' })).toBeNull();
    });
  });

  it('shows the API error when the flag does not exist', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web/flags/missing`);

    expect((await screen.findByRole('alert')).textContent).toBeTruthy();
  });
});

/**
 * Tests for how the console answers a write refused because the org's
 * subscription lapsed.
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
 * Builds an API for an org whose subscription lapsed, holding one project,
 * one environment and one flag.
 *
 * @returns The API.
 */
function lapsed(): FakeFlagvaneApi {
  const api = new FakeFlagvaneApi().seed(
    fakeProject('web', 'Web app'),
    [fakeEnvironment('web', 'staging', 'Staging')],
    [fakeFlag('web', 'new-checkout', 'New checkout')],
  );
  api.lapsed = true;
  return api;
}

/**
 * Asserts the page links to the org's billing page.
 */
async function expectBillingLink(): Promise<void> {
  const link = await screen.findByRole('link', { name: 'Update billing' });
  expect(link.getAttribute('href')).toBe(`/orgs/${FAKE_ORG_ID}/billing`);
}

describe('BillingLapsedNotice', () => {
  it('shows the lapse and links to billing when a new flag is refused', async () => {
    renderConsole(lapsed(), `/orgs/${FAKE_ORG_ID}/projects/web/flags/new`);
    await screen.findByRole('heading', { name: 'New flag' });

    fireEvent.change(screen.getByLabelText('Key'), { target: { value: 'dark-mode' } });
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Dark mode' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create flag' }));

    expect((await screen.findByRole('alert')).textContent).toContain(
      "The org's subscription has lapsed",
    );
    await expectBillingLink();
  });

  it('shows the lapse and links to billing when a switch is refused', async () => {
    renderConsole(lapsed(), `/orgs/${FAKE_ORG_ID}/projects/web`);
    const toggle = await screen.findByRole<HTMLButtonElement>('switch', {
      name: 'New checkout in Staging',
    });
    await waitFor(() => {
      expect(toggle.disabled).toBe(false);
    });

    fireEvent.click(toggle);

    expect((await screen.findByRole('alert')).textContent).toContain(
      "The org's subscription has lapsed",
    );
    await expectBillingLink();
    expect(toggle.getAttribute('aria-checked')).toBe('false');
  });

  it('offers no billing link for any other refusal', async () => {
    const api = lapsed();
    api.lapsed = false;
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web/flags/new`);
    await screen.findByRole('heading', { name: 'New flag' });

    fireEvent.change(screen.getByLabelText('Key'), { target: { value: '-bad key' } });
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Dark mode' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create flag' }));

    await screen.findByRole('alert');
    expect(screen.queryByRole('link', { name: 'Update billing' })).toBeNull();
  });
});

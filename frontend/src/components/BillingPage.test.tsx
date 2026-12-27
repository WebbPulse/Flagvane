/**
 * Tests for the billing page: the plan display, the upgrade to Pro, the
 * customer portal, the return from Checkout and the roles that may act.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { billingPath, orgPath } from '../routes';
import {
  FAKE_CHECKOUT_URL,
  FAKE_ORG_ID,
  FAKE_PORTAL_URL,
  FakeFlagvaneApi,
  fakeBilling,
  fakeOrg,
  FREE_PLAN,
  PRO_PLAN,
} from '../testing/fake-api';
import { FakeIdentity } from '../testing/fake-auth';
import { renderConsole } from '../testing/render';
import { PRO_LOOKUP_KEY } from './BillingPage';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

/**
 * Renders the billing page for a member of the fake org.
 *
 * @param api - The API, already seeded with billing.
 * @param role - The signed-in member's role.
 * @param query - The query string the page opens with.
 * @returns The redirect spy.
 */
function renderBilling(
  api: FakeFlagvaneApi,
  role: Parameters<typeof fakeOrg>[2] = 'owner',
  query = '',
) {
  const redirect = vi.fn<(url: string) => void>();
  api.seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', role));
  renderConsole(api, `${billingPath(FAKE_ORG_ID)}${query}`, new FakeIdentity(true), redirect);
  return redirect;
}

/**
 * Builds an API for an org subscribed to Pro.
 *
 * @returns The API.
 */
function subscribedApi(): FakeFlagvaneApi {
  const api = new FakeFlagvaneApi();
  api.billing = fakeBilling(PRO_PLAN, {
    status: 'active',
    quantity: 1,
    currentPeriodEnd: '2027-01-10T00:00:00Z',
    usage: [
      {
        meter: 'flag.evaluations',
        used: 2_500_000,
        included: 10_000_000,
        periodEnd: '2027-01-10T00:00:00Z',
      },
    ],
  });
  api.hasCustomer = true;
  return api;
}

describe('BillingPage', () => {
  it('shows a new org on the Free plan with its allowance', async () => {
    renderBilling(new FakeFlagvaneApi());

    expect(await screen.findByRole('heading', { name: 'Plan: Free' })).toBeTruthy();
    expect(screen.getByText('Up to 1,000,000 evaluations a month.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Manage billing' })).toBeNull();
  });

  it('sends the owner of a free org to Checkout for Pro', async () => {
    const api = new FakeFlagvaneApi();
    const redirect = renderBilling(api);

    fireEvent.click(await screen.findByRole('button', { name: 'Upgrade to Pro' }));

    await waitFor(() => {
      expect(redirect).toHaveBeenCalledWith(FAKE_CHECKOUT_URL);
    });
    expect(api.checkouts).toEqual([PRO_LOOKUP_KEY]);
  });

  it('lets a billing member upgrade', async () => {
    renderBilling(new FakeFlagvaneApi(), 'billing');

    expect(await screen.findByRole('button', { name: 'Upgrade to Pro' })).toBeTruthy();
  });

  it.each(['admin', 'member'] as const)('shows the plan to a %s without actions', async (role) => {
    renderBilling(new FakeFlagvaneApi(), role);

    expect(await screen.findByRole('heading', { name: 'Plan: Free' })).toBeTruthy();
    expect(
      await screen.findByText(
        'Only an owner or a billing member can change this organization’s plan.',
      ),
    ).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Upgrade to Pro' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Manage billing' })).toBeNull();
  });

  it('shows a Free org its evaluations this month against the allowance', async () => {
    const api = new FakeFlagvaneApi();
    api.billing = fakeBilling(FREE_PLAN, {
      usage: [
        {
          meter: 'flag.evaluations',
          used: 120_000,
          included: 1_000_000,
          periodEnd: '2027-01-01T00:00:00Z',
        },
      ],
    });
    renderBilling(api);

    expect(await screen.findByText('Flag evaluations this month')).toBeTruthy();
    expect(screen.getByText('120,000 of 1,000,000')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows a subscribed org on Pro with its usage, and opens the portal', async () => {
    const api = subscribedApi();
    const redirect = renderBilling(api);

    expect(await screen.findByRole('heading', { name: 'Plan: Pro' })).toBeTruthy();
    expect(
      screen.getByText('10,000,000 evaluations a month included, then billed per extra million.'),
    ).toBeTruthy();
    expect(screen.getByText('Flag evaluations this month')).toBeTruthy();
    expect(screen.getByText('2,500,000 of 10,000,000')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Upgrade to Pro' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Manage billing' }));

    await waitFor(() => {
      expect(redirect).toHaveBeenCalledWith(FAKE_PORTAL_URL);
    });
    expect(api.portalSessions).toBe(1);
  });

  it('shows a lapsed subscription as an alert and offers the portal', async () => {
    const api = subscribedApi();
    api.billing = { ...api.billing, state: 'lapsed', status: 'unpaid' };
    renderBilling(api);

    expect(await screen.findByRole('button', { name: 'Manage billing' })).toBeTruthy();
    expect(
      screen.getAllByRole('alert').some((alert) => alert.dataset['billingState'] === 'lapsed'),
    ).toBe(true);
  });

  it('shows the API’s refusal and stays on the page', async () => {
    const api = new FakeFlagvaneApi();
    api.billing = { ...api.billing, status: 'active' };
    const redirect = renderBilling(api);

    fireEvent.click(await screen.findByRole('button', { name: 'Manage billing' }));

    expect(await screen.findByText('The org has no billing account yet.')).toBeTruthy();
    expect(redirect).not.toHaveBeenCalled();
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Manage billing' }).disabled).toBe(
      false,
    );
  });

  it.each([
    [
      '?checkout=success',
      'Thanks. Your Pro subscription starts as soon as Stripe confirms the payment.',
    ],
    ['?checkout=cancelled', 'Checkout was cancelled. Nothing was charged.'],
  ])('says how Checkout ended for %s', async (query, message) => {
    renderBilling(new FakeFlagvaneApi(), 'owner', query);

    expect(await screen.findByText(message)).toBeTruthy();
  });

  it('is linked from the project picker', async () => {
    const api = new FakeFlagvaneApi().seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme'));
    renderConsole(api, orgPath(FAKE_ORG_ID));

    await screen.findByRole('heading', { name: 'Projects' });
    fireEvent.click(within(screen.getByRole('main')).getByRole('link', { name: 'Billing' }));

    expect(await screen.findByRole('heading', { name: 'Billing' })).toBeTruthy();
  });

  it('is linked from the console navigation', async () => {
    const api = new FakeFlagvaneApi().seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme'));
    renderConsole(api, orgPath(FAKE_ORG_ID));

    const nav = await screen.findByRole('navigation', { name: 'Console' });
    fireEvent.click(within(nav).getByRole('link', { name: 'Billing' }));

    expect(await screen.findByRole('heading', { name: 'Billing' })).toBeTruthy();
  });
});

/**
 * Tests for the page error boundary, through the routed console: a page that
 * fails shows a retry inside a working shell, and the failure is recorded.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { DEFAULT_CHUNK_RELOAD_STORAGE_KEY, lazyWithRecovery } from '@webbpulse/app-shell';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { ComponentType } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { App } from '../App';
import { loadPages, type PageProps } from '../pages/console-page';
import { FAKE_ORG_ID, FakeFlagvaneApi, fakeOrg } from '../testing/fake-api';
import { FAKE_API_BASE_URL, FakeIdentity } from '../testing/fake-auth';
import type { RecordPageError } from './page-errors';
import { PAGE_CHUNK_FAILED, PAGE_FAILED, PAGE_RELOAD, PAGE_RETRY } from './PageErrorBoundary';

/** What the broken pages throw. */
const FAILURE = new Error('internal detail');

/** What a browser reports when a page's chunk cannot be fetched. */
const CHUNK_FAILURE = new TypeError('Failed to fetch dynamically imported module: /assets/b.js');

/** What the billing page shows once it works. */
const RECOVERED = 'Billing works';

beforeEach(() => {
  vi.spyOn(console, 'error').mockImplementation(() => undefined);
});

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
  sessionStorage.clear();
  vi.restoreAllMocks();
});

/**
 * Renders the console on the org's billing page, with a working members page
 * beside it.
 *
 * @param billing - The billing page's component.
 * @param recordPageError - Receives the recorded errors; omitted, the
 *   console's own recorder runs.
 */
function renderBilling(billing: ComponentType<PageProps>, recordPageError?: RecordPageError): void {
  const pages = loadPages({
    './billing/page.ts': { page: { path: 'billing', scope: 'org', component: billing } },
    './members/page.ts': {
      page: { path: 'members', scope: 'org', component: () => <p>Members work</p> },
    },
  });
  render(
    <MemoryRouter initialEntries={[`/orgs/${FAKE_ORG_ID}/billing`]}>
      <App
        api={new FakeFlagvaneApi().seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme'))}
        auth={new FakeIdentity(true).client}
        identityOrigin={FAKE_API_BASE_URL}
        pages={pages}
        {...(recordPageError === undefined ? {} : { recordPageError })}
      />
    </MemoryRouter>,
  );
}

/**
 * Builds a page that throws while rendering until it is repaired.
 *
 * @returns The page and the function that repairs it.
 */
function breakablePage(): { Page: ComponentType<PageProps>; repair: () => void } {
  let broken = true;
  return {
    Page: () => {
      if (broken) {
        throw FAILURE;
      }
      return <p>{RECOVERED}</p>;
    },
    repair: () => {
      broken = false;
    },
  };
}

describe('PageErrorBoundary', () => {
  it('replaces a page that throws and keeps the header and nav', async () => {
    renderBilling(breakablePage().Page);

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain(PAGE_FAILED);
    expect(alert.textContent).not.toContain(FAILURE.message);
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Flagvane');
    expect(screen.getByRole('button', { name: 'Sign out' })).toBeTruthy();
  });

  it('clears the error when the visitor navigates to another page', async () => {
    renderBilling(breakablePage().Page);
    await screen.findByRole('alert');

    fireEvent.click(screen.getByRole('link', { name: 'Members' }));

    expect(await screen.findByText('Members work')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('renders the page again on retry', async () => {
    const { Page, repair } = breakablePage();
    renderBilling(Page);
    await screen.findByRole('alert');

    repair();
    fireEvent.click(screen.getByRole('button', { name: PAGE_RETRY }));

    expect(await screen.findByText(RECOVERED)).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('records the error with the route pattern rather than the URL', async () => {
    const record = vi.fn<RecordPageError>();
    renderBilling(breakablePage().Page, record);
    await screen.findByRole('alert');

    expect(record).toHaveBeenCalledTimes(1);
    expect(record).toHaveBeenCalledWith({
      error: FAILURE,
      pattern: '/orgs/:org/billing',
      componentStack: expect.stringContaining('Page') as unknown,
    });
  });

  it('records to the browser console by default', async () => {
    renderBilling(breakablePage().Page);
    await screen.findByRole('alert');

    expect(console.error).toHaveBeenCalledWith(
      'A console page failed.',
      expect.objectContaining({ pattern: '/orgs/:org/billing' }),
      FAILURE,
    );
  });

  it('offers a reload when a chunk still fails after the automatic reload', async () => {
    sessionStorage.setItem(DEFAULT_CHUNK_RELOAD_STORAGE_KEY, String(Date.now()));
    const record = vi.fn<RecordPageError>();
    renderBilling(
      lazyWithRecovery<PageProps>(() => Promise.reject(CHUNK_FAILURE)),
      record,
    );

    expect((await screen.findByRole('alert')).textContent).toContain(PAGE_CHUNK_FAILED);
    expect(screen.getByRole('button', { name: PAGE_RELOAD })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Members' })).toBeTruthy();
    expect(record).toHaveBeenCalledWith(
      expect.objectContaining({ error: CHUNK_FAILURE, pattern: '/orgs/:org/billing' }),
    );
  });

  it('loads the page afresh on retry when its module failed to evaluate', async () => {
    const load = vi.fn<() => Promise<{ default: ComponentType<PageProps> }>>();
    load.mockRejectedValue(FAILURE);
    renderBilling(lazyWithRecovery(load));
    const retry = await screen.findByRole('button', { name: PAGE_RETRY });

    load.mockResolvedValue({ default: () => <p>{RECOVERED}</p> });
    fireEvent.click(retry);

    expect(await screen.findByText(RECOVERED)).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });
});

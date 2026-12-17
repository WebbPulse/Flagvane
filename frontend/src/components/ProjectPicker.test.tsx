/**
 * Tests for the project picker and its paging.
 */

import { DEFAULT_POLL_INTERVAL_MS, clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { FAKE_ORG_ID, FakeFlagvaneApi, fakeProject } from '../testing/fake-api';
import { renderConsole } from '../testing/render';

afterEach(() => {
  vi.useRealTimers();
  cleanup();
  clearPolledQueryCache();
});

/**
 * Builds an API holding three projects, served two to a page.
 *
 * @returns The API.
 */
function paged(): FakeFlagvaneApi {
  const api = new FakeFlagvaneApi()
    .seed(fakeProject('web', 'Web app'), [], [])
    .seed(fakeProject('ios', 'iOS app'), [], [])
    .seed(fakeProject('api', 'Public API'), [], []);
  api.pageSize = 2;
  return api;
}

describe('ProjectPicker', () => {
  it('draws page one after a single read and offers the rest', async () => {
    const api = paged();
    const list = vi.spyOn(api, 'listProjects');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);

    expect(await screen.findByRole('link', { name: 'Web app' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'iOS app' })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Public API' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Load more projects' })).toBeTruthy();
    expect(list).toHaveBeenCalledTimes(1);
  });

  it('appends the next page when asked and stops at the end', async () => {
    renderConsole(paged(), `/orgs/${FAKE_ORG_ID}`);

    fireEvent.click(await screen.findByRole('button', { name: 'Load more projects' }));

    expect(await screen.findByRole('link', { name: 'Public API' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Web app' })).toBeTruthy();
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Load more projects' })).toBeNull();
    });
  });

  it('re-reads page one on the poll interval and keeps later pages', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = paged();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}`);
    fireEvent.click(await screen.findByRole('button', { name: 'Load more projects' }));
    expect(await screen.findByRole('link', { name: 'Public API' })).toBeTruthy();

    api.projects.set('web', fakeProject('web', 'Web console'));
    await vi.advanceTimersByTimeAsync(DEFAULT_POLL_INTERVAL_MS);

    expect(await screen.findByRole('link', { name: 'Web console' })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Web app' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Public API' })).toBeTruthy();
  });

  it('says when the org has no projects', async () => {
    renderConsole(new FakeFlagvaneApi(), `/orgs/${FAKE_ORG_ID}`);

    expect(await screen.findByText('This organization has no projects yet.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Load more projects' })).toBeNull();
  });
});

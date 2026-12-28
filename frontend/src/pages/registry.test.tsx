/**
 * Tests for the registered pages: each is routed at its path inside the
 * shell, and each page's chunk loads.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { lazyWithRecovery } from '@webbpulse/app-shell';
import { cleanup, render, screen } from '@testing-library/react';
import type { ComponentType } from 'react';
import { MemoryRouter, generatePath } from 'react-router-dom';
import { afterEach, describe, expect, it } from 'vitest';

import { App } from '../App';
import { FAKE_ORG_ID, FakeFlagvaneApi } from '../testing/fake-api';
import { FAKE_API_BASE_URL, FakeIdentity } from '../testing/fake-auth';
import { isPreloadable, loadPages, type PageProps, type RegisteredPage } from './console-page';
import { NOT_FOUND_TITLE } from './not-found/NotFoundPage';
import { CONSOLE_PAGES, consoleNav } from './registry';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

/** The values the registered patterns' parameters are filled with. */
const PARAMS = { org: FAKE_ORG_ID, project: 'web', flag: 'checkout', environment: 'staging' };

/**
 * Builds a page component that names its page and the identity origin it was
 * handed.
 *
 * @param source - The page's module path.
 * @returns The component.
 */
function marker(source: string): ComponentType<PageProps> {
  return function Marker({ identityOrigin }: PageProps) {
    return (
      <p>
        {source} at {identityOrigin}
      </p>
    );
  };
}

/**
 * Renders the console over a set of pages at a path, signed in.
 *
 * @param pages - The pages to route.
 * @param path - The starting URL path.
 */
function renderPages(pages: readonly RegisteredPage[], path: string): void {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App
        api={new FakeFlagvaneApi()}
        auth={new FakeIdentity(true).client}
        identityOrigin={FAKE_API_BASE_URL}
        pages={pages}
      />
    </MemoryRouter>,
  );
}

/** The registered pages with each component swapped for a marker. */
const MARKED_PAGES: readonly RegisteredPage[] = CONSOLE_PAGES.map((page) => ({
  ...page,
  component: marker(page.source),
}));

describe('the page registry', () => {
  it('finds every page module under pages/', () => {
    expect(CONSOLE_PAGES.map(({ pattern }) => pattern).sort()).toEqual([
      '/',
      '/invites',
      '/login',
      '/orgs/:org',
      '/orgs/:org/billing',
      '/orgs/:org/members',
      '/orgs/:org/projects/:project',
      '/orgs/:org/projects/:project/environments',
      '/orgs/:org/projects/:project/flags/:flag',
      '/orgs/:org/projects/:project/flags/:flag/environments/:environment',
      '/orgs/:org/projects/:project/flags/archived',
      '/orgs/:org/projects/:project/flags/new',
      '/orgs/:org/projects/:project/sdk-keys',
      '/orgs/:org/projects/:project/settings',
      '/privacy',
      '/register',
      '/terms',
      '/verify-email',
    ]);
  });

  it.each(CONSOLE_PAGES.map(({ source, pattern }) => [source, pattern]))(
    'routes %s at %s',
    async (source, pattern) => {
      renderPages(MARKED_PAGES, generatePath(pattern, PARAMS));

      expect(await screen.findByText(`${source} at ${FAKE_API_BASE_URL}`)).toBeTruthy();
      expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Flagvane');
    },
  );

  it.each(CONSOLE_PAGES.map(({ source, component }) => [source, component] as const))(
    'loads the chunk of %s',
    async (_source, component) => {
      expect(isPreloadable(component)).toBe(true);
      if (isPreloadable(component)) {
        await expect(component.preload()).resolves.toBeUndefined();
      }
    },
  );

  it('routes a new page module with no change to the app', async () => {
    const fixtures = loadPages({
      './audit/page.ts': { page: { path: 'audit', scope: 'org', component: marker('audit') } },
      './segments/page.ts': {
        page: { path: 'segments/:segment', scope: 'project', component: marker('segment') },
      },
    });
    const pages = [...CONSOLE_PAGES, ...fixtures];

    renderPages(pages, `/orgs/${FAKE_ORG_ID}/audit`);
    expect(await screen.findByText(`audit at ${FAKE_API_BASE_URL}`)).toBeTruthy();
    cleanup();

    renderPages(pages, `/orgs/${FAKE_ORG_ID}/projects/web/segments/beta`);
    expect(await screen.findByText(`segment at ${FAKE_API_BASE_URL}`)).toBeTruthy();
  });

  it('shows a spinner while a page’s chunk loads, then the page', async () => {
    let resolveChunk: (module: { default: ComponentType<PageProps> }) => void = () => undefined;
    const chunk = new Promise<{ default: ComponentType<PageProps> }>((resolve) => {
      resolveChunk = resolve;
    });
    const pages = loadPages({
      './audit/page.ts': {
        page: { path: 'audit', scope: 'org', component: lazyWithRecovery(() => chunk) },
      },
    });

    renderPages(pages, `/orgs/${FAKE_ORG_ID}/audit`);
    expect(await screen.findByRole('status', { name: 'Loading' })).toBeTruthy();
    resolveChunk({ default: marker('audit') });

    expect(await screen.findByText(`audit at ${FAKE_API_BASE_URL}`)).toBeTruthy();
  });

  it('keeps an org page behind the org id check', async () => {
    renderPages(MARKED_PAGES, '/orgs/not-an-org/billing');

    expect(await screen.findByText('Organization not found.')).toBeTruthy();
  });

  it.each([
    '/nowhere',
    `/orgs/${FAKE_ORG_ID}/nowhere`,
    `/orgs/${FAKE_ORG_ID}/projects/web/nowhere`,
  ])('renders the not-found page inside the shell for %s', async (path) => {
    renderPages(MARKED_PAGES, path);

    expect(await screen.findByRole('heading', { name: NOT_FOUND_TITLE })).toBeTruthy();
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Flagvane');
  });

  it('links the org pages that declare navigation', () => {
    expect(consoleNav('org').map(({ label, pattern }) => [label, pattern])).toEqual([
      ['Members', '/orgs/:org/members'],
      ['Billing', '/orgs/:org/billing'],
    ]);
  });
});

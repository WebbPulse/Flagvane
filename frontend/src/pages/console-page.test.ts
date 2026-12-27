/**
 * Tests for the page module checks: what a page module may export and which
 * pages collide.
 */

import { describe, expect, it } from 'vitest';

import { loadPages, navEntries, PageRegistryError, type ConsolePage } from './console-page';

/** A stand-in page component. */
function Stub() {
  return null;
}

/**
 * Builds a page module exporting a page.
 *
 * @param page - The page's fields over a public index page.
 * @returns The module's exports.
 */
function pageModule(page: Partial<ConsolePage>): { page: ConsolePage } {
  return { page: { path: '', scope: 'public', component: Stub, ...page } };
}

describe('loadPages', () => {
  it('turns each module into a page with its full route pattern', () => {
    const pages = loadPages({
      './billing/page.ts': pageModule({ path: 'billing', scope: 'org' }),
      './flags/edit/page.ts': pageModule({ path: 'flags/:flag', scope: 'project' }),
      './home/page.ts': pageModule({ path: '', scope: 'account' }),
      './login/page.ts': pageModule({ path: 'login', scope: 'public' }),
    });

    expect(pages.map(({ source, pattern }) => [source, pattern])).toEqual([
      ['./billing/page.ts', '/orgs/:org/billing'],
      ['./flags/edit/page.ts', '/orgs/:org/projects/:project/flags/:flag'],
      ['./home/page.ts', '/'],
      ['./login/page.ts', '/login'],
    ]);
  });

  it('rejects two pages claiming the same path', () => {
    expect(() =>
      loadPages({
        './a/page.ts': pageModule({ path: 'billing', scope: 'org' }),
        './b/page.ts': pageModule({ path: 'billing', scope: 'org' }),
      }),
    ).toThrow(
      new PageRegistryError('./b/page.ts: /orgs/:org/billing is already registered by ./a/page.ts'),
    );
  });

  it('rejects two pages whose paths differ only in parameter names', () => {
    expect(() =>
      loadPages({
        './a/page.ts': pageModule({ path: 'flags/:flag', scope: 'project' }),
        './b/page.ts': pageModule({ path: 'flags/:key', scope: 'project' }),
      }),
    ).toThrow(PageRegistryError);
  });

  it('rejects an account page and a public page on the same path', () => {
    expect(() =>
      loadPages({
        './a/page.ts': pageModule({ path: 'settings', scope: 'account' }),
        './b/page.ts': pageModule({ path: 'settings', scope: 'public' }),
      }),
    ).toThrow(PageRegistryError);
  });

  it('rejects an unknown scope', () => {
    expect(() =>
      loadPages({
        './a/page.ts': { page: { path: 'audit', scope: 'team', component: Stub } },
      }),
    ).toThrow(/\.\/a\/page\.ts: .*scope/s);
  });

  it.each(['/billing', 'billing/', 'flags//new', 'Billing', '*', 'flags/:'])(
    'rejects the path %j',
    (path) => {
      expect(() => loadPages({ './a/page.ts': pageModule({ path }) })).toThrow(/path/);
    },
  );

  it('rejects a module that exports no page', () => {
    expect(() => loadPages({ './a/page.ts': { Page: Stub } })).toThrow(PageRegistryError);
  });

  it('rejects a page whose component is not a component', () => {
    expect(() =>
      loadPages({ './a/page.ts': { page: { path: '', scope: 'public', component: 'Stub' } } }),
    ).toThrow(/component/);
  });

  it('rejects a misspelt field', () => {
    expect(() =>
      loadPages({
        './a/page.ts': { page: { path: '', scope: 'public', component: Stub, navv: {} } },
      }),
    ).toThrow(PageRegistryError);
  });
});

describe('navEntries', () => {
  it('lists one scope’s links by section, then order, then label', () => {
    const pages = loadPages({
      './a/page.ts': pageModule({
        path: 'settings',
        scope: 'org',
        nav: { label: 'Settings', section: 'Manage', order: 2 },
      }),
      './b/page.ts': pageModule({
        path: 'members',
        scope: 'org',
        nav: { label: 'Members', section: 'Manage', order: 1 },
      }),
      './c/page.ts': pageModule({
        path: 'billing',
        scope: 'org',
        nav: { label: 'Billing', section: 'Account', order: 9 },
      }),
      './d/page.ts': pageModule({ path: 'hidden', scope: 'org' }),
      './e/page.ts': pageModule({
        path: 'segments',
        scope: 'project',
        nav: { label: 'Segments', section: 'Manage', order: 0 },
      }),
    });

    expect(navEntries(pages, 'org')).toEqual([
      { label: 'Billing', section: 'Account', order: 9, pattern: '/orgs/:org/billing' },
      { label: 'Members', section: 'Manage', order: 1, pattern: '/orgs/:org/members' },
      { label: 'Settings', section: 'Manage', order: 2, pattern: '/orgs/:org/settings' },
    ]);
  });
});

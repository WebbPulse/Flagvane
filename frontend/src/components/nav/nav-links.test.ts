/**
 * Tests for the navigation links built from the page registry's entries.
 */

import { describe, expect, it } from 'vitest';

import { navEntries, loadPages } from '../../pages/console-page';
import { FAKE_ORG_ID } from '../../testing/fake-api';
import { consoleScope, navLinks, orgSwitchPath, projectSwitchPath } from './nav-links';

const OTHER_ORG = FAKE_ORG_ID.replace(/.$/, FAKE_ORG_ID.endsWith('0') ? '1' : '0');

/**
 * Builds a page module.
 *
 * @param scope - The page's scope.
 * @param path - Its path within the scope.
 * @param label - Its link text, or undefined for a page without a link.
 * @param section - Its link's section.
 * @param order - Its link's place in the section.
 * @returns The module.
 */
function pageModule(
  scope: 'org' | 'project',
  path: string,
  label?: string,
  section = '',
  order = 0,
): unknown {
  return {
    page: {
      scope,
      path,
      component: () => null,
      ...(label === undefined ? {} : { nav: { label, section, order } }),
    },
  };
}

const PAGES = loadPages({
  './a': pageModule('project', 'settings', 'Settings', 'Project', 90),
  './b': pageModule('project', 'keys', 'Keys', 'Project', 10),
  './c': pageModule('project', '', 'Flags', 'Flags', 10),
  './d': pageModule('project', 'flags/:flag'),
  './e': pageModule('project', 'flags/archived', 'Archived flags', 'Flags', 20),
  './f': pageModule('org', 'billing', 'Billing', 'Organization', 20),
  './g': pageModule('org', 'members', 'Members', 'Organization', 10),
});
const ENTRIES = { org: navEntries(PAGES, 'org'), project: navEntries(PAGES, 'project') };
const ORG = `/orgs/${FAKE_ORG_ID}`;
const PROJECT = `${ORG}/projects/web`;

/**
 * Lists the labels of the links marked current.
 *
 * @param pathname - The open URL path.
 * @returns The labels.
 */
function currentLabels(pathname: string): string[] {
  return navLinks(ENTRIES, pathname)
    .filter((link) => link.current)
    .map((link) => link.label);
}

describe('consoleScope', () => {
  it('reads the org and project, and ignores a malformed org id', () => {
    expect(consoleScope(`${PROJECT}/settings`)).toEqual({ org: FAKE_ORG_ID, project: 'web' });
    expect(consoleScope(`${ORG}/billing`)).toEqual({ org: FAKE_ORG_ID, project: undefined });
    expect(consoleScope('/orgs/nope/projects/web')).toEqual({ org: undefined, project: undefined });
  });
});

describe('navLinks', () => {
  it('lists the project links, then the org links, in registry order', () => {
    expect(navLinks(ENTRIES, PROJECT).map(({ label, to }) => [label, to])).toEqual([
      ['Flags', PROJECT],
      ['Archived flags', `${PROJECT}/flags/archived`],
      ['Keys', `${PROJECT}/keys`],
      ['Settings', `${PROJECT}/settings`],
      ['Members', `${ORG}/members`],
      ['Billing', `${ORG}/billing`],
    ]);
  });

  it('lists only the org links outside a project, and none outside an org', () => {
    expect(navLinks(ENTRIES, ORG).map((link) => link.label)).toEqual(['Members', 'Billing']);
    expect(navLinks(ENTRIES, '/')).toEqual([]);
  });

  it('marks the one section the open page belongs to', () => {
    expect(currentLabels(PROJECT)).toEqual(['Flags']);
    expect(currentLabels(`${PROJECT}/flags/new-banner`)).toEqual(['Flags']);
    expect(currentLabels(`${PROJECT}/flags/archived`)).toEqual(['Archived flags']);
    expect(currentLabels(`${PROJECT}/settings`)).toEqual(['Settings']);
    expect(currentLabels(ORG)).toEqual([]);
  });
});

describe('switching', () => {
  it('keeps the org section, and leaves a project for the org home', () => {
    expect(orgSwitchPath(ENTRIES, `${ORG}/billing`, OTHER_ORG)).toBe(`/orgs/${OTHER_ORG}/billing`);
    expect(orgSwitchPath(ENTRIES, `${PROJECT}/settings`, OTHER_ORG)).toBe(`/orgs/${OTHER_ORG}`);
  });

  it('keeps the project section, and opens the flags from anywhere else', () => {
    expect(projectSwitchPath(ENTRIES, `${PROJECT}/keys`, FAKE_ORG_ID, 'mobile')).toBe(
      `${ORG}/projects/mobile/keys`,
    );
    expect(projectSwitchPath(ENTRIES, `${PROJECT}/flags/banner`, FAKE_ORG_ID, 'mobile')).toBe(
      `${ORG}/projects/mobile`,
    );
    expect(projectSwitchPath(ENTRIES, `${ORG}/billing`, FAKE_ORG_ID, 'mobile')).toBe(
      `${ORG}/projects/mobile`,
    );
  });
});

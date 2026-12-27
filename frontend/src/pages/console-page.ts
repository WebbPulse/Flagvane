/**
 * The shape of a console page module, and the checks that turn the modules
 * found under `pages/` into the console's route list.
 *
 * @packageDocumentation
 */

import type { RecoverableLazy } from '@webbpulse/app-shell';
import type { ComponentType } from 'react';
import { z } from 'zod';

/**
 * Where a page sits in the route tree. `public` pages need no session and do
 * their own guarding; `account` pages need a session; `org` pages sit under
 * `/orgs/:org` behind the org id check; `project` pages sit under
 * `/orgs/:org/projects/:project`.
 */
export const PAGE_SCOPES = ['public', 'account', 'org', 'project'] as const;

/** One of {@link PAGE_SCOPES}. */
export type PageScope = (typeof PAGE_SCOPES)[number];

/** The route pattern each scope's page paths are relative to. */
export const SCOPE_BASES: Readonly<Record<PageScope, string>> = {
  public: '/',
  account: '/',
  org: '/orgs/:org',
  project: '/orgs/:org/projects/:project',
};

/** What the console hands every page component. */
export interface PageProps {
  /** The origin the identity routes are served from; empty means the console's own. */
  identityOrigin: string;
  /** Sends the browser to a page outside the console. */
  redirect: (url: string) => void;
}

/** How a page appears in its scope's navigation. */
export interface PageNav {
  /** The link text. */
  label: string;
  /** The group of links the page belongs to. */
  section: string;
  /** Where the link sorts within its section, lowest first. */
  order: number;
}

/** What a page module exports as `page`. */
export interface ConsolePage {
  /**
   * The path relative to the scope's base, without leading or trailing
   * slashes, such as `billing` or `flags/:flag`. Empty is the scope's index.
   */
  path: string;
  /** Where the page sits in the route tree. */
  scope: PageScope;
  /** The page, usually a `lazyWithRecovery` component so it loads as its own chunk. */
  component: ComponentType<PageProps>;
  /** The page's navigation link; pages without one are reached by links only. */
  nav?: PageNav | undefined;
}

/** A page accepted into the registry. */
export interface RegisteredPage extends ConsolePage {
  /** The module the page came from, for error messages. */
  source: string;
  /** The full route pattern, such as `/orgs/:org/billing`. */
  pattern: string;
}

/** A navigation link built from a page's `nav` entry. */
export interface NavEntry extends PageNav {
  /** The full route pattern the link points at, for `generatePath`. */
  pattern: string;
}

/** Thrown when a page module is malformed or two pages claim the same route. */
export class PageRegistryError extends Error {
  /**
   * Builds the error.
   *
   * @param message - What is wrong and in which module.
   */
  constructor(message: string) {
    super(message);
    this.name = 'PageRegistryError';
  }
}

/**
 * Says whether a value can be rendered as a React component.
 *
 * @param value - The candidate.
 * @returns Whether it is a function component, a class, or an exotic
 *   component such as `memo` or `lazy`.
 */
function isComponent(value: unknown): value is ComponentType<PageProps> {
  return (
    typeof value === 'function' ||
    (typeof value === 'object' && value !== null && '$$typeof' in value)
  );
}

/** One path segment: a literal or a `:param`. */
const SEGMENT = String.raw`(?::[A-Za-z][A-Za-z0-9]*|[a-z0-9][a-z0-9-]*)`;

/** A relative path: empty, or segments joined by single slashes. */
const RELATIVE_PATH = new RegExp(`^(?:${SEGMENT}(?:/${SEGMENT})*)?$`);

/** Validates what a page module exports. */
const pageModuleSchema = z.object({
  page: z.strictObject({
    path: z.string().regex(RELATIVE_PATH, 'must be relative, like "billing" or "flags/:flag"'),
    scope: z.enum(PAGE_SCOPES),
    component: z.custom<ComponentType<PageProps>>(isComponent, 'must be a React component'),
    nav: z
      .strictObject({
        label: z.string().min(1),
        section: z.string().min(1),
        order: z.number().int(),
      })
      .optional(),
  }),
});

/**
 * Joins a scope's base and a relative path into a full route pattern.
 *
 * @param scope - The page's scope.
 * @param path - The page's relative path.
 * @returns The pattern, such as `/orgs/:org/billing`.
 */
export function routePattern(scope: PageScope, path: string): string {
  const base = SCOPE_BASES[scope];
  if (path === '') {
    return base;
  }
  return base === '/' ? `/${path}` : `${base}/${path}`;
}

/**
 * The form two patterns share when they match the same URLs, with every
 * parameter name blanked.
 *
 * @param pattern - A full route pattern.
 * @returns The pattern with each `:name` reduced to `:`.
 */
function routeShape(pattern: string): string {
  return pattern.replace(/:[A-Za-z0-9]+/g, ':');
}

/**
 * Checks page modules and turns them into the console's pages.
 *
 * @param modules - Each module's exports, keyed by its path, as
 *   `import.meta.glob` returns them.
 * @returns The pages, sorted by module path.
 * @throws PageRegistryError When a module does not export a valid `page`, or
 *   two pages match the same URLs.
 */
export function loadPages(modules: Readonly<Record<string, unknown>>): readonly RegisteredPage[] {
  const claimed = new Map<string, string>();
  return Object.keys(modules)
    .sort()
    .map((source) => {
      const parsed = pageModuleSchema.safeParse(modules[source]);
      if (!parsed.success) {
        throw new PageRegistryError(`${source}: ${z.prettifyError(parsed.error)}`);
      }
      const { page } = parsed.data;
      const pattern = routePattern(page.scope, page.path);
      const shape = routeShape(pattern);
      const owner = claimed.get(shape);
      if (owner !== undefined) {
        throw new PageRegistryError(`${source}: ${pattern} is already registered by ${owner}`);
      }
      claimed.set(shape, source);
      return { ...page, source, pattern };
    });
}

/**
 * Lists the navigation links of one scope's pages.
 *
 * @param pages - The registered pages.
 * @param scope - The scope whose links to list.
 * @returns The links, by section, then order, then label.
 */
export function navEntries(
  pages: readonly RegisteredPage[],
  scope: PageScope,
): readonly NavEntry[] {
  return pages
    .filter((page) => page.scope === scope)
    .flatMap(({ nav, pattern }) => (nav === undefined ? [] : [{ ...nav, pattern }]))
    .sort(
      (a, b) =>
        a.section.localeCompare(b.section) || a.order - b.order || a.label.localeCompare(b.label),
    );
}

/**
 * Says whether a page component is split into its own chunk that can be
 * loaded ahead of use.
 *
 * @param component - The page component.
 * @returns Whether it carries `preload`, as `lazyWithRecovery` components do.
 */
export function isPreloadable(
  component: ComponentType<PageProps>,
): component is RecoverableLazy<PageProps> {
  return 'preload' in component && typeof component.preload === 'function';
}

/**
 * Loads a page's chunk without rendering it, so navigating to it does not
 * suspend.
 *
 * @param page - The page.
 * @returns Resolves once the page renders without suspending; at once for a
 *   page that is not split into its own chunk.
 */
export async function preloadPage(page: ConsolePage): Promise<void> {
  if (isPreloadable(page.component)) {
    await page.component.preload();
  }
}

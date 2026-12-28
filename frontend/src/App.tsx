/**
 * Root component of the Flagvane console: the session, the API client and the
 * routes built from the page registry.
 */

import { RequireAuth } from '@webbpulse/auth/react-router';
import { AuthProvider, type AnyAuthClient } from '@webbpulse/auth/react';
import { Spinner, ToastProvider } from '@webbpulse/ui';
import { Suspense, type ReactElement } from 'react';
import { Route, Routes } from 'react-router-dom';

import { FlagvaneApiContext } from './api/context';
import type { FlagvaneApi } from './api/flagvane';
import { Layout } from './components/Layout';
import { OrgRoute } from './components/OrgRoute';
import type { PageProps, PageScope, RegisteredPage } from './pages/console-page';
import { NotFoundPage } from './pages/not-found/NotFoundPage';
import { CONSOLE_PAGES } from './pages/registry';
import { SIGN_IN_PATH } from './routes';

export { DEVICE_APPROVAL_PATH } from './routes';

/** Props of {@link App}. */
export interface AppProps {
  /** The management API every page reads and writes through. */
  api: FlagvaneApi;
  /** The session client the API client takes its access token from. */
  auth: AnyAuthClient;
  /**
   * The origin the identity routes, and so the device approval page, are
   * served from. Empty means the console's own origin.
   */
  identityOrigin: string;
  /**
   * Sends the browser to a page outside the console, such as Stripe or the
   * device approval page; defaults to a full navigation.
   */
  redirect?: (url: string) => void;
  /** The pages to route; defaults to every page module under `pages/`. */
  pages?: readonly RegisteredPage[];
}

/**
 * Sends the browser to another site.
 *
 * @param url - The absolute URL.
 */
function assignLocation(url: string): void {
  window.location.assign(url);
}

/** Shown while the session settles or a page's chunk loads. */
const LOADING = <Spinner label="Loading" />;

/**
 * Builds the routes of one scope's pages, relative to the scope's parent
 * route.
 *
 * @param pages - Every registered page.
 * @param scope - The scope to build.
 * @param props - What every page component receives.
 * @returns One route per page in the scope.
 */
function scopeRoutes(
  pages: readonly RegisteredPage[],
  scope: PageScope,
  props: PageProps,
): ReactElement[] {
  return pages
    .filter((page) => page.scope === scope)
    .map(({ component: Page, path, source }) => {
      const element = (
        <Suspense fallback={LOADING}>
          <Page {...props} />
        </Suspense>
      );
      return path === '' ? (
        <Route key={source} index element={element} />
      ) : (
        <Route key={source} path={path} element={element} />
      );
    });
}

/**
 * Renders the console's routes inside the shell. Public pages, such as
 * sign-in, registration and email verification, guard themselves; every other
 * page needs a session, and a visitor without one, or whose session ends, is
 * sent to sign-in and returned afterwards. Org pages sit behind the org id
 * check. A URL matching no page renders the not-found page. The caller
 * supplies the router.
 *
 * @param props - The API and session clients, the identity origin, the
 *   redirect out of the console, and the pages to route.
 * @returns The console.
 */
export function App({
  api,
  auth,
  identityOrigin,
  redirect = assignLocation,
  pages = CONSOLE_PAGES,
}: AppProps) {
  const pageProps: PageProps = { identityOrigin, redirect };
  return (
    <AuthProvider client={auth}>
      <FlagvaneApiContext value={api}>
        <ToastProvider>
          <Routes>
            <Route element={<Layout />}>
              {scopeRoutes(pages, 'public', pageProps)}
              <Route element={<RequireAuth signInPath={SIGN_IN_PATH} fallback={LOADING} />}>
                {scopeRoutes(pages, 'account', pageProps)}
                <Route path="orgs/:org" element={<OrgRoute />}>
                  {scopeRoutes(pages, 'org', pageProps)}
                  <Route path="projects/:project">{scopeRoutes(pages, 'project', pageProps)}</Route>
                </Route>
              </Route>
              <Route path="*" element={<NotFoundPage />} />
            </Route>
          </Routes>
        </ToastProvider>
      </FlagvaneApiContext>
    </AuthProvider>
  );
}

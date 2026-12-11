/**
 * Root component of the Flagvane console: the session, the API client and the
 * routes.
 */

import { RequireAuth, RequireGuest } from '@webbpulse/auth/react-router';
import { AuthProvider, type AnyAuthClient } from '@webbpulse/auth/react';
import { Spinner } from '@webbpulse/ui';
import { Route, Routes } from 'react-router-dom';

import { FlagvaneApiContext } from './api/context';
import type { FlagvaneApi } from './api/flagvane';
import { BillingPage } from './components/BillingPage';
import { FlagCreatePage } from './components/FlagCreatePage';
import { FlagEditPage } from './components/FlagEditPage';
import { FlagList } from './components/FlagList';
import { Layout } from './components/Layout';
import { OrgPicker } from './components/OrgPicker';
import { OrgRoute } from './components/OrgRoute';
import { ProjectPicker } from './components/ProjectPicker';
import { RegisterPage } from './components/RegisterPage';
import { SignInPage } from './components/SignInPage';
import { VerifyEmailPage } from './components/VerifyEmailPage';
import { REGISTER_PATH, SIGN_IN_PATH, VERIFY_EMAIL_PATH } from './routes';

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
}

/**
 * Sends the browser to another site.
 *
 * @param url - The absolute URL.
 */
function assignLocation(url: string): void {
  window.location.assign(url);
}

/** Where the identity routes serve the `flagvane login` approval page. */
export const DEVICE_APPROVAL_PATH = '/api/auth/device';

/** The identity pages a signed-in visitor on sign-in may be handed back to. */
const DEVICE_HAND_OFF_PATHS: readonly string[] = [DEVICE_APPROVAL_PATH];

/** Shown while the session settles. */
const SESSION_LOADING = <Spinner label="Loading" />;

/**
 * Renders the console's routes inside the shell. Every page but sign-in,
 * registration and email verification needs a session; a visitor without one, or whose session ends, is sent to sign-in
 * and returned afterwards. A sign-in reached from the device approval page
 * hands the browser back to it, after a fresh sign-in when it asks for one.
 * The caller supplies the router.
 *
 * @param props - The API and session clients, the identity origin, and the
 *   redirect out of the console.
 * @returns The console.
 */
export function App({ api, auth, identityOrigin, redirect = assignLocation }: AppProps) {
  return (
    <AuthProvider client={auth}>
      <FlagvaneApiContext value={api}>
        <Routes>
          <Route element={<Layout />}>
            <Route
              path={SIGN_IN_PATH}
              element={
                <RequireGuest
                  home="/"
                  signInPath={SIGN_IN_PATH}
                  handOffPaths={DEVICE_HAND_OFF_PATHS}
                  identityOrigin={identityOrigin}
                  onHandOff={redirect}
                  fallback={SESSION_LOADING}
                >
                  <SignInPage
                    handOffPaths={DEVICE_HAND_OFF_PATHS}
                    identityOrigin={identityOrigin}
                    onHandOff={redirect}
                  />
                </RequireGuest>
              }
            />
            <Route
              path={REGISTER_PATH}
              element={
                <RequireGuest
                  home="/"
                  signInPath={SIGN_IN_PATH}
                  identityOrigin=""
                  fallback={SESSION_LOADING}
                >
                  <RegisterPage />
                </RequireGuest>
              }
            />
            <Route path={VERIFY_EMAIL_PATH} element={<VerifyEmailPage />} />
            <Route element={<RequireAuth signInPath={SIGN_IN_PATH} fallback={SESSION_LOADING} />}>
              <Route index element={<OrgPicker />} />
              <Route path="orgs/:org" element={<OrgRoute />}>
                <Route index element={<ProjectPicker />} />
                <Route path="billing" element={<BillingPage redirect={redirect} />} />
                <Route path="projects/:project" element={<FlagList />} />
                <Route path="projects/:project/flags/new" element={<FlagCreatePage />} />
                <Route path="projects/:project/flags/:flag" element={<FlagEditPage />} />
              </Route>
            </Route>
            <Route path="*" element={<p>Page not found.</p>} />
          </Route>
        </Routes>
      </FlagvaneApiContext>
    </AuthProvider>
  );
}

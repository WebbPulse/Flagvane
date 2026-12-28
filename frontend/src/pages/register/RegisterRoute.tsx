/**
 * The registration route: the registration form, for visitors without a
 * session.
 */

import { RequireGuest } from '@webbpulse/auth/react-router';
import { Spinner } from '@webbpulse/ui';

import { RegisterPage } from '../../components/RegisterPage';
import { SIGN_IN_PATH } from '../../routes';
import { homeAfterSignIn } from '../accept-invite/invite-token';

/**
 * Renders the registration form for a visitor without a session; a signed-in
 * visitor goes home, or to the invite they opened.
 *
 * @returns The guarded registration form.
 */
export function RegisterRoute() {
  return (
    <RequireGuest
      home={homeAfterSignIn()}
      signInPath={SIGN_IN_PATH}
      identityOrigin=""
      fallback={<Spinner label="Loading" />}
    >
      <RegisterPage />
    </RequireGuest>
  );
}

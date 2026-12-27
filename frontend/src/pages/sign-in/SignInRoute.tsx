/**
 * The sign-in route: the sign-in form, for visitors without a session.
 */

import { RequireGuest } from '@webbpulse/auth/react-router';
import { Spinner } from '@webbpulse/ui';

import { SignInPage } from '../../components/SignInPage';
import { DEVICE_HAND_OFF_PATHS, SIGN_IN_PATH } from '../../routes';
import { homeAfterSignIn } from '../accept-invite/invite-token';
import type { PageProps } from '../console-page';

/**
 * Renders the sign-in form for a visitor without a session. A signed-in
 * visitor goes home, to the invite they opened, or back to the device approval page that sent them.
 *
 * @param props - The identity origin and the redirect out of the console.
 * @returns The guarded sign-in form.
 */
export function SignInRoute({ identityOrigin, redirect }: PageProps) {
  return (
    <RequireGuest
      home={homeAfterSignIn()}
      signInPath={SIGN_IN_PATH}
      handOffPaths={DEVICE_HAND_OFF_PATHS}
      identityOrigin={identityOrigin}
      onHandOff={redirect}
      fallback={<Spinner label="Loading" />}
    >
      <SignInPage
        handOffPaths={DEVICE_HAND_OFF_PATHS}
        identityOrigin={identityOrigin}
        onHandOff={redirect}
      />
    </RequireGuest>
  );
}

/**
 * The page a verification email links to: it spends the link's token once and
 * sends the visitor on to sign-in.
 */

import { useAuthClient, useEmailVerificationLink } from '@webbpulse/auth/react';
import { Link, Navigate, useLocation } from 'react-router-dom';

import { REGISTER_PATH, SIGN_IN_AFTER_VERIFY_PATH, SIGN_IN_PATH } from '../routes';
import { ErrorList } from './ErrorList';
import { ResendVerificationForm } from './ResendVerificationForm';

/** Shown while the token is being spent. */
export const VERIFYING = 'Verifying your email address…';

/** Shown for a link that arrived without its token. */
export const LINK_MISSING_TOKEN =
  'This link is missing its token. Open the link from your email again.';

/** Shown when the request could not be made, such as a network failure. */
export const VERIFICATION_FAILED =
  'Your email address could not be verified. Try again in a moment.';

/**
 * Renders the verification outcome. A confirmed address goes straight to
 * sign-in, which says it is verified; a refused or missing token stays here
 * with the reason and the ways on.
 *
 * @returns The page.
 */
export function VerifyEmailPage() {
  const client = useAuthClient();
  const location = useLocation();
  const state = useEmailVerificationLink({
    client,
    url: `${location.pathname}${location.search}`,
  });

  switch (state.kind) {
    case 'confirming':
      return (
        <section>
          <h2>Verify your email</h2>
          <p>{VERIFYING}</p>
        </section>
      );
    case 'confirmed':
      return <Navigate to={SIGN_IN_AFTER_VERIFY_PATH} replace />;
    case 'missing-token':
      return <VerificationRefused message={LINK_MISSING_TOKEN} />;
    case 'refused':
      return <VerificationRefused message={state.message} />;
    case 'failed':
      return <VerificationRefused message={VERIFICATION_FAILED} />;
  }
}

/** Props of {@link VerificationRefused}. */
interface VerificationRefusedProps {
  /** Why the address was not verified. */
  message: string;
}

/**
 * Renders a verification that did not go through, with a form to request a
 * new link and links to sign in or register again.
 *
 * @param props - The reason.
 * @returns The refusal.
 */
function VerificationRefused({ message }: VerificationRefusedProps) {
  return (
    <section>
      <h2>Verify your email</h2>
      <ErrorList messages={[message]} />
      <h3>Send a new link</h3>
      <ResendVerificationForm />
      <p>
        <Link to={SIGN_IN_PATH}>Go to sign in</Link> or <Link to={REGISTER_PATH}>register</Link>
      </p>
    </section>
  );
}

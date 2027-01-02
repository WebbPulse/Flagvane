/**
 * The registration page: an email and password form against the Flagvane
 * API's identity routes.
 */

import { ApiError, getWebbPulseError } from '@webbpulse/api-client';
import { useAuth, useAuthClient } from '@webbpulse/auth/react';
import { Button, Field, Input } from '@webbpulse/ui';
import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';

import { PRIVACY_PATH, SIGN_IN_PATH, TERMS_PATH } from '../routes';
import { ACCOUNT_UNKNOWN, isAccountUnknown } from '../session';
import { ErrorList } from './ErrorList';
import { ResendVerificationForm } from './ResendVerificationForm';

/** Shown when the request never reached the identity routes, such as a network failure. */
export const REGISTRATION_FAILED = 'Registration failed. Try again in a moment.';

/**
 * Shown after a registration that issued no session. The identity routes give
 * the same answer for a new address and a taken one, so the sentence promises
 * nothing about which it was.
 */
export const CHECK_YOUR_EMAIL = 'Check your email for a link to verify your address, then sign in.';

/** The code the identity routes refuse a new account with until its address is verified. */
const VERIFICATION_REQUIRED_CODE = 'EMAIL_VERIFICATION_REQUIRED';

/**
 * Whether a refused registration only means the new account must verify its
 * address before signing in.
 *
 * @param error - The thrown value.
 * @returns True for the verification-required refusal.
 */
function needsVerification(error: unknown): boolean {
  return (
    error instanceof ApiError && getWebbPulseError(error).errorCode === VERIFICATION_REQUIRED_CODE
  );
}

/**
 * Renders the registration form. A registration that signs the user in leaves
 * the page through the guest guard around it; one that needs the address
 * verified first says to check the inbox and offers to send a new link.
 *
 * @returns The page.
 */
export function RegisterPage() {
  const client = useAuthClient();
  const { isBusy } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [problem, setProblem] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [awaitingVerification, setAwaitingVerification] = useState(false);

  /**
   * Registers the entered email and password.
   *
   * @param event - The form submission.
   */
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setProblem(null);
    setSubmitting(true);
    client.signUp({ email: email.trim(), password }).then(
      (outcome) => {
        setSubmitting(false);
        if (!outcome.signedIn) {
          setAwaitingVerification(true);
        }
      },
      (error: unknown) => {
        setSubmitting(false);
        if (needsVerification(error)) {
          setAwaitingVerification(true);
          return;
        }
        if (isAccountUnknown(error)) {
          setProblem(ACCOUNT_UNKNOWN);
          return;
        }
        setProblem(
          error instanceof ApiError ? getWebbPulseError(error).message : REGISTRATION_FAILED,
        );
      },
    );
  };

  if (awaitingVerification) {
    return (
      <section>
        <h2>Check your email</h2>
        <p>{CHECK_YOUR_EMAIL}</p>
        <h3>No email?</h3>
        <ResendVerificationForm initialEmail={email.trim()} />
        <p>
          <Link to={SIGN_IN_PATH}>Go to sign in</Link>
        </p>
      </section>
    );
  }

  return (
    <section>
      <h2>Create an account</h2>
      <ErrorList messages={problem === null ? [] : [problem]} />
      <form onSubmit={submit}>
        <Field label="Email">
          {(control) => (
            <Input
              {...control}
              name="email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(event) => {
                setEmail(event.target.value);
              }}
            />
          )}
        </Field>
        <Field label="Password">
          {(control) => (
            <Input
              {...control}
              name="password"
              type="password"
              autoComplete="new-password"
              required
              value={password}
              onChange={(event) => {
                setPassword(event.target.value);
              }}
            />
          )}
        </Field>
        <p>
          By creating an account you agree to the <Link to={TERMS_PATH}>Terms of Service</Link> and
          acknowledge the <Link to={PRIVACY_PATH}>Privacy Policy</Link>.
        </p>
        <Button type="submit" loading={isBusy || submitting}>
          Create account
        </Button>
      </form>
      <p>
        Already have an account? <Link to={SIGN_IN_PATH}>Sign in</Link>
      </p>
    </section>
  );
}

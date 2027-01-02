/**
 * The sign-in page: an email and password form against the Flagvane API's
 * identity routes.
 */

import { useAuth } from '@webbpulse/auth/react';
import { identityHandOff } from '@webbpulse/auth/react-router';
import { Button, Field, Input } from '@webbpulse/ui';
import { useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';

import { REGISTER_PATH, VERIFIED_PARAM } from '../routes';
import { ACCOUNT_UNKNOWN, isAccountUnknown } from '../session';
import { SignalHoist } from './Brand';
import { ErrorList } from './ErrorList';

/** Shown for any refused sign-in, so the page never says which field was wrong. */
export const SIGN_IN_FAILED = 'Sign-in failed. Check your email and password and try again.';

/** Shown when the account needs a second factor, which the console cannot collect yet. */
export const SECOND_FACTOR_UNSUPPORTED =
  'This account needs a second sign-in step, which the console does not support yet.';

/** Shown when the visitor arrives from a verification link that went through. */
export const EMAIL_VERIFIED = 'Your email address is verified. Sign in to continue.';

/** Props of {@link SignInPage}. */
export interface SignInPageProps {
  /** The identity pages, such as the device approval page, a sign-in may hand back to. */
  handOffPaths: readonly string[];
  /** The origin the device approval page must sit on; empty means the console's own. */
  identityOrigin: string;
  /** Sends the browser back to the device approval page. */
  onHandOff: (url: string) => void;
}

/**
 * Renders the sign-in form. A successful sign-in leaves the page through the
 * guest guard around it, except a fresh sign-in the device approval page asked
 * for with `prompt=login`, which the guard keeps on the form and this page
 * sends back to the approval page itself. A page load refused because its account
 * cannot be read says so above the form.
 *
 * @param props - The hand-off paths, the identity origin and the way back to
 *   the approval page.
 * @returns The page.
 */
export function SignInPage({ handOffPaths, identityOrigin, onHandOff }: SignInPageProps) {
  const { error, login, isBusy } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [problem, setProblem] = useState<string | null>(null);
  const [searchParams] = useSearchParams();
  const justVerified = searchParams.has(VERIFIED_PARAM);
  const message = problem ?? (isAccountUnknown(error) ? ACCOUNT_UNKNOWN : null);
  const handOff = identityHandOff(searchParams.toString(), { handOffPaths, identityOrigin });

  /**
   * Signs in with the entered credentials.
   *
   * @param event - The form submission.
   */
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setProblem(null);
    login({ email: email.trim(), password }).then(
      (outcome) => {
        if (outcome.mfaRequired) {
          setProblem(SECOND_FACTOR_UNSUPPORTED);
        } else if (handOff?.reauthenticate === true) {
          onHandOff(handOff.returnTo);
        }
      },
      (refusal: unknown) => {
        setProblem(isAccountUnknown(refusal) ? ACCOUNT_UNKNOWN : SIGN_IN_FAILED);
      },
    );
  };

  return (
    <section className="fv-sign-in">
      <SignalHoist />
      <div className="fv-sign-in-card">
        <h2>Sign in</h2>
        {justVerified ? <p role="status">{EMAIL_VERIFIED}</p> : null}
        <ErrorList messages={message === null ? [] : [message]} />
        <form onSubmit={submit}>
          <Field label="Email">
            {(control) => (
              <Input
                {...control}
                name="email"
                type="email"
                autoComplete="username"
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
                autoComplete="current-password"
                required
                value={password}
                onChange={(event) => {
                  setPassword(event.target.value);
                }}
              />
            )}
          </Field>
          <Button type="submit" loading={isBusy}>
            Sign in
          </Button>
        </form>
        <p>
          New to Flagvane? <Link to={REGISTER_PATH}>Create an account</Link>
        </p>
      </div>
    </section>
  );
}

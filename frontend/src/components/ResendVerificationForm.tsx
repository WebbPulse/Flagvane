/**
 * A form that asks the identity routes to mail a new verification link.
 */

import type { EmailRequestOutcome } from '@webbpulse/auth';
import { useAuthClient, useEmailVerificationResend } from '@webbpulse/auth/react';
import { Button, Field, Input } from '@webbpulse/ui';
import { useState, type FormEvent } from 'react';

import { ErrorList } from './ErrorList';

/**
 * Shown after an accepted request when the server sends no wording of its own.
 * The identity routes accept every address alike, so the sentence promises
 * nothing about whether the address has an account.
 */
export const VERIFICATION_LINK_REQUESTED =
  'If that address has an account that still needs verifying, a new link is on its way.';

/** Shown when the identity routes refuse the request for sending too often. */
export const RESEND_RATE_LIMITED = 'Too many links were requested. Try again later.';

/** Shown when the deployment has no way to send email. */
export const RESEND_UNAVAILABLE = 'Verification email is not available right now.';

/** Shown when the request could not be made, such as a network failure. */
export const RESEND_FAILED = 'A new link could not be requested. Try again in a moment.';

/** What the form shows under its button after a request. */
type ResendNotice = { kind: 'sent'; text: string } | { kind: 'problem'; text: string };

/**
 * Turns a request's answer into what the form shows.
 *
 * @param outcome - The identity routes' answer.
 * @returns The notice.
 */
function noticeFor(outcome: EmailRequestOutcome): ResendNotice {
  if (outcome.ok) {
    return { kind: 'sent', text: outcome.detail ?? VERIFICATION_LINK_REQUESTED };
  }
  switch (outcome.reason) {
    case 'rate-limited':
      return { kind: 'problem', text: RESEND_RATE_LIMITED };
    case 'unavailable':
      return { kind: 'problem', text: RESEND_UNAVAILABLE };
  }
}

/** Props of {@link ResendVerificationForm}. */
export interface ResendVerificationFormProps {
  /** The address to fill in, such as the one just registered. */
  initialEmail?: string;
}

/**
 * Renders an email field and a "Send a new link" button. Every accepted request
 * shows the same sentence, so the form never reveals whether an account exists;
 * the button waits out the cooldown after each one.
 *
 * @param props - The address to start with.
 * @returns The form.
 */
export function ResendVerificationForm({ initialEmail = '' }: ResendVerificationFormProps) {
  const client = useAuthClient();
  const { send, sending, remaining } = useEmailVerificationResend({ client });
  const [email, setEmail] = useState(initialEmail);
  const [notice, setNotice] = useState<ResendNotice | null>(null);

  /**
   * Requests a new link for the entered address.
   *
   * @param event - The form submission.
   */
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setNotice(null);
    send(email.trim()).then(
      (outcome) => {
        if (outcome !== null) {
          setNotice(noticeFor(outcome));
        }
      },
      () => {
        setNotice({ kind: 'problem', text: RESEND_FAILED });
      },
    );
  };

  return (
    <form onSubmit={submit} aria-label="Request a new verification link">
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
      <Button type="submit" variant="secondary" disabled={remaining > 0} loading={sending}>
        Send a new link
      </Button>
      {remaining > 0 ? <p>You can request another link in {remaining} seconds.</p> : null}
      {notice?.kind === 'sent' ? <p role="status">{notice.text}</p> : null}
      <ErrorList messages={notice?.kind === 'problem' ? [notice.text] : []} />
    </form>
  );
}

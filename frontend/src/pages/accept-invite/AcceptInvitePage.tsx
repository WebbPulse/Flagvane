/**
 * The page an invite email links to: the signed-in invitee accepts or declines
 * joining the org.
 */

import { errorMessage, getErrorCode, type ErrorMessageOptions } from '@webbpulse/api-client';
import { useMutationWithRefetch } from '@webbpulse/api-client/react';
import { useAuth } from '@webbpulse/auth/react';
import type { OrgSummary } from '@webbpulse/tenancy';
import { Button, Spinner } from '@webbpulse/ui';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, Navigate } from 'react-router-dom';

import { useFlagvaneApi } from '../../api/context';
import { acceptInvite } from '../../api/invites';
import { queryKeys } from '../../api/query-keys';
import { ErrorList } from '../../components/ErrorList';
import { ROLE_LABELS } from '../../components/org-roles';
import { ResendVerificationForm } from '../../components/ResendVerificationForm';
import { INVITES_PATH, orgPath, SIGN_IN_PATH } from '../../routes';
import { captureInviteToken, dropInviteToken, heldInviteToken } from './invite-token';

/** Shown for a link that arrived without a usable token. */
export const INVITE_LINK_INCOMPLETE =
  'This invite link is incomplete. Open the link from your email again.';

/** Shown when the request could not be made, such as a network failure. */
export const ACCEPT_FAILED = 'The invite could not be accepted. Try again in a moment.';

/** The refusal of an invite sent to another address. */
const WRONG_ACCOUNT_CODE = 'invite_wrong_account';

/** The refusal of an account whose address is not verified. */
const NOT_VERIFIED_CODE = 'email_not_verified';

/** What each refusal means to the invitee, by `error_code`. */
const REFUSALS: NonNullable<ErrorMessageOptions['overrides']> = {
  invite_not_found: () =>
    'This invite is no longer valid. It was already used, withdrawn, or replaced by a newer email. Ask for a new one.',
  invite_expired: () => 'This invite has expired. Ask the person who invited you to send it again.',
  already_member: () => 'You already belong to this organization.',
  [WRONG_ACCOUNT_CODE]: () =>
    'This invite was sent to a different email address. Sign in with the address it was sent to.',
  [NOT_VERIFIED_CODE]: () => 'Verify your email address, then accept the invite.',
  seat_limit_reached: () =>
    'The organization’s plan has no free seat. Ask an owner or admin to free a seat or upgrade, then try again.',
};

/** The refusals no retry can change, after which the token is worthless. */
const FINAL_REFUSALS: ReadonlySet<string> = new Set([
  'invite_not_found',
  'invite_expired',
  'already_member',
]);

/** How the invite was settled. */
type Outcome =
  | { kind: 'accepted'; org: OrgSummary }
  | { kind: 'declined' }
  | { kind: 'refused'; message: string };

/**
 * Renders the invite for whoever opened the link. A visitor without a session
 * goes to sign-in and comes back; the token waits in the tab and never enters
 * a URL.
 *
 * @returns The page.
 */
export function AcceptInvitePage() {
  const { isAuthenticated, isLoading } = useAuth();
  const [token, setToken] = useState(heldInviteToken);
  const [outcome, setOutcome] = useState<Outcome | null>(null);

  useEffect(() => {
    const readLink = (): void => {
      if (captureInviteToken()) {
        setToken(heldInviteToken());
        setOutcome(null);
      }
    };
    window.addEventListener('hashchange', readLink);
    return () => {
      window.removeEventListener('hashchange', readLink);
    };
  }, []);

  if (outcome !== null) {
    return <InviteOutcome outcome={outcome} />;
  }
  if (token === null) {
    return (
      <section>
        <h2>Join an organization</h2>
        <ErrorList messages={[INVITE_LINK_INCOMPLETE]} />
        <p>
          <Link to="/">Go to your organizations</Link>
        </p>
      </section>
    );
  }
  if (isLoading) {
    return <Spinner label="Loading" />;
  }
  if (!isAuthenticated) {
    return <Navigate to={SIGN_IN_PATH} state={{ from: { pathname: INVITES_PATH } }} replace />;
  }
  return (
    <InviteDecision
      key={token}
      token={token}
      onSettled={(settled) => {
        dropInviteToken();
        setToken(null);
        setOutcome(settled);
      }}
    />
  );
}

/** Props of {@link InviteDecision}. */
interface InviteDecisionProps {
  /** The token from the link. */
  token: string;
  /** Called once the invite is accepted, declined or found dead. */
  onSettled: (outcome: Outcome) => void;
}

/**
 * Asks whether to join, and shows a refusal that can still be put right, such
 * as the wrong account or a full plan, next to the way to do so.
 *
 * @param props - The token and what to do once settled.
 * @returns The question.
 */
function InviteDecision({ token, onSettled }: InviteDecisionProps) {
  const api = useFlagvaneApi();
  const { isBusy, logout } = useAuth();
  const accept = useMutationWithRefetch(() => acceptInvite(api.http, token), queryKeys.myOrgs());
  const code = getErrorCode(accept.error);

  const join = (): void => {
    accept.mutate().then(
      (org) => {
        onSettled({ kind: 'accepted', org });
      },
      (error: unknown) => {
        const refusal = getErrorCode(error);
        if (refusal !== undefined && FINAL_REFUSALS.has(refusal)) {
          onSettled({
            kind: 'refused',
            message: errorMessage(error, ACCEPT_FAILED, { overrides: REFUSALS }),
          });
        }
      },
    );
  };

  return (
    <section>
      <h2>Join an organization</h2>
      <p>You were invited to join an organization on Flagvane.</p>
      <ErrorList
        messages={
          accept.error === null
            ? []
            : [errorMessage(accept.error, ACCEPT_FAILED, { overrides: REFUSALS })]
        }
      />
      <div className="fv-invite-actions">
        {code === WRONG_ACCOUNT_CODE ? (
          <Button
            loading={isBusy}
            onClick={() => {
              void logout();
            }}
          >
            Use another account
          </Button>
        ) : (
          <Button loading={accept.isMutating} onClick={join}>
            Accept invite
          </Button>
        )}
        <Button
          variant="outline"
          disabled={accept.isMutating}
          onClick={() => {
            onSettled({ kind: 'declined' });
          }}
        >
          Decline
        </Button>
      </div>
      {code === NOT_VERIFIED_CODE ? <ResendVerificationForm /> : null}
    </section>
  );
}

/** Props of {@link InviteOutcome}. */
interface InviteOutcomeProps {
  /** How the invite was settled. */
  outcome: Outcome;
}

/**
 * Says how the invite was settled, taking focus so it is announced in place of
 * the buttons that are gone.
 *
 * @param props - The outcome.
 * @returns The outcome.
 */
function InviteOutcome({ outcome }: InviteOutcomeProps) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus();
  }, []);

  const titled = (title: string, body: ReactNode) => (
    <section>
      <h2 ref={heading} tabIndex={-1}>
        {title}
      </h2>
      {body}
    </section>
  );

  switch (outcome.kind) {
    case 'accepted':
      return titled(
        `You joined ${outcome.org.name}`,
        <>
          <p>Your role is {ROLE_LABELS[outcome.org.role]}.</p>
          <p>
            <Link to={orgPath(outcome.org.orgId)}>Open {outcome.org.name}</Link>
          </p>
        </>,
      );
    case 'declined':
      return titled(
        'Invite declined',
        <>
          <p>
            You did not join. The link in your email still works until it expires, if you change
            your mind.
          </p>
          <p>
            <Link to="/">Go to your organizations</Link>
          </p>
        </>,
      );
    case 'refused':
      return titled(
        'Invite not accepted',
        <>
          <ErrorList messages={[outcome.message]} />
          <p>
            <Link to="/">Go to your organizations</Link>
          </p>
        </>,
      );
  }
}

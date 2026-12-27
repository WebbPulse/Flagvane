/**
 * The invites of an org nobody has accepted yet, with the form to send one and
 * controls to resend or revoke each.
 */

import { errorMessage } from '@webbpulse/api-client';
import { useMutationWithRefetch, usePolledQuery } from '@webbpulse/api-client/react';
import type { OrgRole } from '@webbpulse/tenancy';
import {
  Badge,
  Button,
  ConfirmDialog,
  LoadError,
  SkeletonRows,
  Table,
  type TableColumn,
} from '@webbpulse/ui';
import { useEffect, useRef, useState } from 'react';

import { useFlagvaneApi } from '../../api/context';
import {
  listInvites,
  resendInvite,
  revokeInvite,
  type InviteDelivery,
  type PendingInvite,
} from '../../api/invites';
import { queryKeys } from '../../api/query-keys';
import { ErrorList } from '../../components/ErrorList';
import { ROLE_LABELS } from '../../components/org-roles';
import { INVITE_REFUSALS } from './invite-refusals';
import { InviteForm } from './InviteForm';

/** Formats the day an invite expires, in the reader's locale. */
const EXPIRES_FORMAT = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' });

/** Props of {@link PendingInvites}. */
export interface PendingInvitesProps {
  /** The org id. */
  org: string;
  /** The signed-in user's role, which may manage members. */
  managerRole: OrgRole;
}

/** What the signed-in user may do to the pending invites. */
interface InviteControls {
  /** The signed-in user's role. */
  managerRole: OrgRole;
  /** Whether a resend is in flight. */
  resending: boolean;
  /** Called with an invite to mail again. */
  onResend: (invite: PendingInvite) => void;
  /** Called with an invite to withdraw. */
  onRevoke: (invite: PendingInvite) => void;
}

/**
 * Builds the table's columns. Only an owner gets controls on an invite to the
 * owner role, by the API's rule.
 *
 * @param controls - What the signed-in user may do.
 * @returns The columns.
 */
function inviteColumns({
  managerRole,
  resending,
  onResend,
  onRevoke,
}: InviteControls): TableColumn<PendingInvite>[] {
  return [
    {
      key: 'email',
      header: 'Email',
      cell: (invite) => (
        <span className="fv-member-id">
          {invite.email}
          {invite.expired ? <Badge>Expired</Badge> : null}
        </span>
      ),
    },
    { key: 'role', header: 'Role', cell: (invite) => ROLE_LABELS[invite.role] },
    {
      key: 'expires',
      header: 'Expires',
      cell: (invite) => (
        <span className="fv-env-cell">
          <span className="fv-env-cell-label" aria-hidden="true">
            Expires
          </span>
          <time dateTime={invite.expires_at}>
            {EXPIRES_FORMAT.format(new Date(invite.expires_at))}
          </time>
        </span>
      ),
    },
    {
      key: 'actions',
      header: 'Actions',
      cell: (invite) =>
        managerRole === 'owner' || invite.role !== 'owner' ? (
          <span className="fv-invite-actions">
            <Button
              variant="outline"
              size="sm"
              disabled={resending}
              aria-label={`Resend the invite to ${invite.email}`}
              onClick={() => {
                onResend(invite);
              }}
            >
              Resend
            </Button>
            <Button
              variant="outline"
              size="sm"
              aria-label={`Revoke the invite to ${invite.email}`}
              onClick={() => {
                onRevoke(invite);
              }}
            >
              Revoke
            </Button>
          </span>
        ) : null,
    },
  ];
}

/**
 * Renders the invite form and the pending invites, for an owner or admin.
 *
 * @param props - The org and the signed-in user's role.
 * @returns The section.
 */
export function PendingInvites({ org, managerRole }: PendingInvitesProps) {
  const api = useFlagvaneApi();
  const [revoking, setRevoking] = useState<PendingInvite | null>(null);
  const [notice, setNotice] = useState('');
  const [unsent, setUnsent] = useState<string | null>(null);
  const noticeRef = useRef<HTMLParagraphElement>(null);
  const revokedId = useRef<string | null>(null);

  const invites = usePolledQuery(({ signal }) => listInvites(api.http, org, { signal }), {
    queryKey: queryKeys.invites(org),
  });
  const resend = useMutationWithRefetch(
    (inviteId: string) => resendInvite(api.http, org, inviteId),
    queryKeys.invites(org),
  );
  const revocation = useMutationWithRefetch(
    (inviteId: string) => revokeInvite(api.http, org, inviteId),
    queryKeys.invites(org),
  );

  useEffect(() => {
    const revoked = revokedId.current;
    if (
      revoked !== null &&
      revoking === null &&
      invites.data?.some(({ invite_id }) => invite_id === revoked) === false
    ) {
      revokedId.current = null;
      noticeRef.current?.focus();
    }
  }, [invites.data, revoking]);

  const clearOutcome = (): void => {
    setNotice('');
    setUnsent(null);
    resend.reset();
  };

  const reportDelivery = (sent: InviteDelivery): void => {
    clearOutcome();
    if (sent.email_sent) {
      setNotice(`An invite was sent to ${sent.email}.`);
    } else {
      setUnsent(
        `The invite to ${sent.email} is saved, but its email was not sent. Resend it later.`,
      );
    }
  };

  const mailAgain = (invite: PendingInvite): void => {
    clearOutcome();
    resend.mutate(invite.invite_id).then(reportDelivery, () => {
      void invites.refetch();
    });
  };

  const confirmRevocation = async (invite: PendingInvite): Promise<void> => {
    clearOutcome();
    try {
      await revocation.mutate(invite.invite_id);
    } catch (error) {
      void invites.refetch();
      throw error;
    }
    revokedId.current = invite.invite_id;
    setNotice(`The invite to ${invite.email} was revoked.`);
  };

  const errors = [
    unsent,
    invites.error === null || invites.data === null
      ? null
      : errorMessage(invites.error, 'The pending invites could not be refreshed.'),
    resend.error === null
      ? null
      : errorMessage(resend.error, 'The invite could not be resent.', {
          overrides: INVITE_REFUSALS,
        }),
  ].filter((message) => message !== null);

  return (
    <div className="fv-invites">
      <h3>Invite someone</h3>
      <InviteForm org={org} managerRole={managerRole} onInvited={reportDelivery} />
      <h3>Pending invites</h3>
      <p role="status" ref={noticeRef} tabIndex={-1}>
        {notice}
      </p>
      <ErrorList messages={errors} />
      {invites.isLoading ? <SkeletonRows label="Loading invites" /> : null}
      {invites.data === null && invites.error !== null ? (
        <LoadError
          message={errorMessage(invites.error, 'The pending invites could not be loaded.')}
          onRetry={() => {
            void invites.refetch();
          }}
        />
      ) : null}
      {invites.data === null ? null : (
        <Table
          label="Pending invites"
          columns={inviteColumns({
            managerRole,
            resending: resend.isMutating,
            onResend: mailAgain,
            onRevoke: setRevoking,
          })}
          rows={invites.data}
          rowKey={(invite) => invite.invite_id}
          emptyState="No invites are waiting."
        />
      )}
      {revoking === null ? null : (
        <ConfirmDialog
          open
          onOpenChange={(open) => {
            if (!open) {
              setRevoking(null);
              revocation.reset();
            }
          }}
          title="Revoke invite?"
          variant="destructive"
          confirmLabel="Revoke"
          onConfirm={() => confirmRevocation(revoking)}
          error={
            revocation.error === null
              ? undefined
              : errorMessage(revocation.error, 'The invite could not be revoked.')
          }
        >
          The link mailed to {revoking.email} stops working straight away.
        </ConfirmDialog>
      )}
    </div>
  );
}

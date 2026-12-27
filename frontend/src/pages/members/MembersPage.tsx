/**
 * An org's members: who belongs to it and with which role, with controls to
 * change a role, remove a member, or leave.
 */

import { errorMessage } from '@webbpulse/api-client';
import { useMutationWithRefetch, usePolledQuery } from '@webbpulse/api-client/react';
import { useAuthClient } from '@webbpulse/auth/react';
import {
  canInOrg,
  isOrgRole,
  MY_ORGS_PATH,
  ORG_ROLES,
  parseOrgSummaries,
  type OrgRole,
} from '@webbpulse/tenancy';
import {
  Badge,
  Button,
  ConfirmDialog,
  LoadError,
  Select,
  SkeletonRows,
  Table,
  type TableColumn,
} from '@webbpulse/ui';
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';

import { readCallerId } from '../../api/caller';
import { useFlagvaneApi } from '../../api/context';
import {
  changeMemberRole,
  leaveOrg,
  listMembers,
  removeMember,
  type OrgMember,
} from '../../api/members';
import { queryKeys } from '../../api/query-keys';
import { ErrorList } from '../../components/ErrorList';
import { PageHeader } from '../../components/PageHeader';
import { useRouteParam } from '../../routes';

/** What each role is called on screen. */
const ROLE_LABELS: Record<OrgRole, string> = {
  owner: 'Owner',
  admin: 'Admin',
  billing: 'Billing',
  member: 'Member',
  viewer: 'Viewer',
};

/** Formats the day a member joined, in the reader's locale. */
const JOINED_FORMAT = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' });

/** What the signed-in user may do to the member list. */
interface MemberControls {
  /** The signed-in user's id, or null when it is not known. */
  callerId: string | null;
  /** The signed-in user's role, or null when they may not manage members. */
  managerRole: OrgRole | null;
  /** Whether a role change is being saved. */
  saving: boolean;
  /** Called with a member and the role chosen for them. */
  onRoleChange: (member: OrgMember, role: OrgRole) => void;
  /** Called with a member to remove. */
  onRemove: (member: OrgMember) => void;
}

/** A role change to one's own membership, waiting to be confirmed. */
interface OwnRoleChange {
  /** The signed-in user's membership. */
  member: OrgMember;
  /** The role chosen. */
  role: OrgRole;
}

/**
 * Whether a manager may change or remove a member, by the API's rule that only
 * an owner may touch an owner.
 *
 * @param managerRole - The signed-in user's role, or null when they manage no one.
 * @param member - The member.
 * @returns True when the API would accept the change.
 */
function mayManage(managerRole: OrgRole | null, member: OrgMember): boolean {
  return managerRole === 'owner' || (managerRole !== null && member.role !== 'owner');
}

/**
 * Builds the table's columns. The controls column shows only to someone who
 * manages members.
 *
 * @param controls - What the signed-in user may do.
 * @returns The columns.
 */
function memberColumns({
  callerId,
  managerRole,
  saving,
  onRoleChange,
  onRemove,
}: MemberControls): TableColumn<OrgMember>[] {
  const roleOptions = ORG_ROLES.filter((role) => role !== 'owner' || managerRole === 'owner').map(
    (role) => ({ value: role, label: ROLE_LABELS[role] }),
  );
  const columns: TableColumn<OrgMember>[] = [
    {
      key: 'member',
      header: 'Member',
      cell: (member) => (
        <span className="fv-member-id">
          <code>{member.user_id}</code>
          {member.user_id === callerId ? <Badge>You</Badge> : null}
        </span>
      ),
    },
    {
      key: 'role',
      header: 'Role',
      cell: (member) =>
        mayManage(managerRole, member) ? (
          <Select
            aria-label={`Role of ${member.user_id}`}
            options={roleOptions}
            value={member.role}
            disabled={saving}
            onValueChange={(role) => {
              if (isOrgRole(role) && role !== member.role) {
                onRoleChange(member, role);
              }
            }}
          />
        ) : (
          ROLE_LABELS[member.role]
        ),
    },
    {
      key: 'joined',
      header: 'Joined',
      cell: (member) => (
        <span className="fv-env-cell">
          <span className="fv-env-cell-label" aria-hidden="true">
            Joined
          </span>
          <time dateTime={member.created_at}>
            {JOINED_FORMAT.format(new Date(member.created_at))}
          </time>
        </span>
      ),
    },
  ];
  if (managerRole === null) {
    return columns;
  }
  return [
    ...columns,
    {
      key: 'actions',
      header: 'Actions',
      cell: (member) =>
        mayManage(managerRole, member) && member.user_id !== callerId ? (
          <Button
            variant="outline"
            size="sm"
            aria-label={`Remove ${member.user_id}`}
            onClick={() => {
              onRemove(member);
            }}
          >
            Remove
          </Button>
        ) : null,
    },
  ];
}

/**
 * Renders the org's members with their roles. Owners and admins may change
 * roles and remove members; everyone may leave. Removing, leaving and changing
 * one's own role are confirmed first, and a refusal is shown where it happened.
 *
 * @returns The page.
 */
export function MembersPage() {
  const api = useFlagvaneApi();
  const org = useRouteParam('org');
  const navigate = useNavigate();
  const callerId = readCallerId(useAuthClient().getAccessToken());
  const [removing, setRemoving] = useState<OrgMember | null>(null);
  const [leaving, setLeaving] = useState(false);
  const [ownChange, setOwnChange] = useState<OwnRoleChange | null>(null);
  const [notice, setNotice] = useState('');
  const noticeRef = useRef<HTMLParagraphElement>(null);
  const removedId = useRef<string | null>(null);

  const members = usePolledQuery(({ signal }) => listMembers(api.http, org, { signal }), {
    queryKey: queryKeys.members(org),
  });
  const orgs = usePolledQuery(
    async ({ signal }) => (await api.http.get(MY_ORGS_PATH, { signal })).data,
    { queryKey: queryKeys.myOrgs(), parse: parseOrgSummaries },
  );
  const summary = orgs.data?.find(({ orgId }) => orgId === org);
  const orgName = summary?.name ?? 'this organization';
  const managerRole =
    summary !== undefined && canInOrg(summary, 'members:manage') ? summary.role : null;

  const roleChange = useMutationWithRefetch(
    (userId: string, role: OrgRole) => changeMemberRole(api.http, org, userId, role),
    [queryKeys.members(org), queryKeys.myOrgs()],
  );
  const removal = useMutationWithRefetch(
    (userId: string) => removeMember(api.http, org, userId),
    queryKeys.members(org),
  );
  const departure = useMutationWithRefetch(() => leaveOrg(api.http, org), queryKeys.myOrgs());

  useEffect(() => {
    const removed = removedId.current;
    if (
      removed !== null &&
      removing === null &&
      members.data?.some(({ user_id }) => user_id === removed) === false
    ) {
      removedId.current = null;
      noticeRef.current?.focus();
    }
  }, [members.data, removing]);

  const saveRole = async (member: OrgMember, role: OrgRole): Promise<void> => {
    setNotice('');
    try {
      await roleChange.mutate(member.user_id, role);
    } catch (error) {
      void members.refetch();
      throw error;
    }
    setNotice(`${member.user_id} now has the role ${ROLE_LABELS[role]}.`);
  };

  const confirmRemoval = async (member: OrgMember): Promise<void> => {
    setNotice('');
    try {
      await removal.mutate(member.user_id);
    } catch (error) {
      void members.refetch();
      throw error;
    }
    removedId.current = member.user_id;
    setNotice(`${member.user_id} was removed from ${orgName}.`);
  };

  const confirmDeparture = async (): Promise<void> => {
    await departure.mutate();
    void navigate('/');
  };

  const count = members.data?.length;
  const errors = [
    members.error === null || members.data === null
      ? null
      : errorMessage(members.error, 'The member list could not be refreshed.'),
    orgs.error === null ? null : errorMessage(orgs.error, 'Your role could not be loaded.'),
    roleChange.error === null || ownChange !== null
      ? null
      : errorMessage(roleChange.error, 'The role could not be changed.'),
  ].filter((message) => message !== null);

  return (
    <section className="fv-members">
      <PageHeader
        title="Members"
        description={
          count === undefined ? undefined : `${String(count)} ${count === 1 ? 'member' : 'members'}`
        }
        actions={
          <Button
            variant="outline"
            onClick={() => {
              setLeaving(true);
            }}
          >
            Leave organization
          </Button>
        }
      />
      <p role="status" ref={noticeRef} tabIndex={-1}>
        {notice}
      </p>
      <ErrorList messages={errors} />
      {members.isLoading ? <SkeletonRows label="Loading members" /> : null}
      {members.data === null && members.error !== null ? (
        <LoadError
          message={errorMessage(members.error, 'The members could not be loaded.')}
          onRetry={() => {
            void members.refetch();
          }}
        />
      ) : null}
      {members.data === null ? null : (
        <Table
          label="Members"
          columns={memberColumns({
            callerId,
            managerRole,
            saving: roleChange.isMutating,
            onRoleChange: (member, role) => {
              if (member.user_id === callerId) {
                roleChange.reset();
                setOwnChange({ member, role });
              } else {
                saveRole(member, role).catch(() => undefined);
              }
            },
            onRemove: setRemoving,
          })}
          rows={members.data}
          rowKey={(member) => member.user_id}
          emptyState="This organization has no members."
        />
      )}
      {removing === null ? null : (
        <ConfirmDialog
          open
          onOpenChange={(open) => {
            if (!open) {
              setRemoving(null);
              removal.reset();
            }
          }}
          title="Remove member?"
          variant="destructive"
          confirmLabel="Remove"
          onConfirm={() => confirmRemoval(removing)}
          error={
            removal.error === null
              ? undefined
              : errorMessage(removal.error, 'The member could not be removed.')
          }
        >
          <code>{removing.user_id}</code> loses access to {orgName} straight away.
        </ConfirmDialog>
      )}
      {ownChange === null ? null : (
        <ConfirmDialog
          open
          onOpenChange={(open) => {
            if (!open) {
              setOwnChange(null);
              roleChange.reset();
            }
          }}
          title="Change your own role?"
          variant="destructive"
          confirmLabel="Change role"
          onConfirm={() => saveRole(ownChange.member, ownChange.role)}
          error={
            roleChange.error === null
              ? undefined
              : errorMessage(roleChange.error, 'The role could not be changed.')
          }
        >
          Your role changes from {ROLE_LABELS[ownChange.member.role]} to{' '}
          {ROLE_LABELS[ownChange.role]}. You may not be able to change it back yourself.
        </ConfirmDialog>
      )}
      {leaving ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => {
            if (!open) {
              setLeaving(false);
              departure.reset();
            }
          }}
          title={`Leave ${orgName}?`}
          variant="destructive"
          confirmLabel="Leave"
          onConfirm={confirmDeparture}
          error={
            departure.error === null
              ? undefined
              : errorMessage(departure.error, 'You could not leave the organization.')
          }
        >
          You lose access to its projects and flags straight away.
        </ConfirmDialog>
      ) : null}
    </section>
  );
}

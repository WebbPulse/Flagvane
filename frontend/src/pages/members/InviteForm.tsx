/**
 * The form inviting an email address to an org with a role.
 */

import { errorMessage } from '@webbpulse/api-client';
import { useMutationWithRefetch } from '@webbpulse/api-client/react';
import { isOrgRole, type OrgRole } from '@webbpulse/tenancy';
import { Button, Field, Input, Select } from '@webbpulse/ui';
import { useState, type FormEvent } from 'react';

import { useFlagvaneApi } from '../../api/context';
import { createInvite, inviteCreateSchema, type InviteDelivery } from '../../api/invites';
import { queryKeys } from '../../api/query-keys';
import { ErrorList } from '../../components/ErrorList';
import { grantableRoles } from '../../components/org-roles';
import { INVITE_REFUSALS } from './invite-refusals';

/** The role a new invite starts with. */
const DEFAULT_ROLE: OrgRole = 'member';

/** Props of {@link InviteForm}. */
export interface InviteFormProps {
  /** The org id. */
  org: string;
  /** The signed-in user's role, which decides the roles offered. */
  managerRole: OrgRole;
  /** Called with an invite once it is created. */
  onInvited: (invite: InviteDelivery) => void;
}

/**
 * Renders the form. A sent invite clears the address and keeps the role; a
 * refusal leaves both to correct.
 *
 * @param props - The org, the manager's role and what to do once invited.
 * @returns The form.
 */
export function InviteForm({ org, managerRole, onInvited }: InviteFormProps) {
  const api = useFlagvaneApi();
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<OrgRole>(DEFAULT_ROLE);
  const [problem, setProblem] = useState<string | undefined>(undefined);
  const invite = useMutationWithRefetch(
    (address: string, granted: OrgRole) => createInvite(api.http, org, address, granted),
    queryKeys.invites(org),
  );

  /**
   * Checks the address and sends the invite.
   *
   * @param event - The form submission.
   */
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    invite.reset();
    const parsed = inviteCreateSchema.safeParse({ email, role });
    if (!parsed.success) {
      setProblem(parsed.error.issues[0]?.message);
      return;
    }
    setProblem(undefined);
    invite.mutate(parsed.data.email, parsed.data.role).then(
      (sent) => {
        setEmail('');
        onInvited(sent);
      },
      () => undefined,
    );
  };

  return (
    <form onSubmit={submit} noValidate aria-label="Invite someone">
      <Field label="Email" error={problem}>
        {(control) => (
          <Input
            {...control}
            name="invite-email"
            type="email"
            autoComplete="off"
            required
            value={email}
            onChange={(event) => {
              setEmail(event.target.value);
            }}
          />
        )}
      </Field>
      <Field label="Role">
        {(control) => (
          <Select
            {...control}
            options={grantableRoles(managerRole)}
            value={role}
            onValueChange={(value) => {
              if (isOrgRole(value)) {
                setRole(value);
              }
            }}
          />
        )}
      </Field>
      <ErrorList
        messages={
          invite.error === null
            ? []
            : [
                errorMessage(invite.error, 'The invite could not be sent.', {
                  overrides: INVITE_REFUSALS,
                }),
              ]
        }
      />
      <Button type="submit" loading={invite.isMutating}>
        Send invite
      </Button>
    </form>
  );
}

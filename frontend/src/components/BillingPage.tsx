/**
 * An org's billing: its plan and usage, the upgrade to Pro through Stripe
 * Checkout, and the Stripe customer portal for a subscribed org.
 */

import { errorMessage } from '@webbpulse/api-client';
import { usePolledQuery } from '@webbpulse/api-client/react';
import type { BillingSummary, LimitView } from '@webbpulse/billing';
import { BillingStatusBanner, UsageMeters } from '@webbpulse/billing/react';
import { canInOrg } from '@webbpulse/tenancy';
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { queryKeys } from '../api/query-keys';
import { CHECKOUT_PARAM, orgPath, useRouteParam } from '../routes';
import { ErrorList } from './ErrorList';

/** The Stripe price lookup key of the Pro plan. */
export const PRO_LOOKUP_KEY = 'flag_pro_monthly';

/** What the page says on returning from Checkout, by the `checkout` parameter's value. */
const CHECKOUT_OUTCOMES: Readonly<Record<string, string>> = {
  success: 'Thanks. Your Pro subscription starts as soon as Stripe confirms the payment.',
  cancelled: 'Checkout was cancelled. Nothing was charged.',
};

/** Props of {@link BillingPage}. */
export interface BillingPageProps {
  /** Sends the browser to a Stripe page. */
  redirect: (url: string) => void;
}

/**
 * Describes one plan limit for display.
 *
 * @param limit - The limit.
 * @returns The sentence.
 */
function describeLimit(limit: LimitView): string {
  const amount = limit.included.toLocaleString('en-US');
  if (limit.kind === 'overage') {
    return `${amount} evaluations a month included, then billed per extra million.`;
  }
  return `Up to ${amount} evaluations a month.`;
}

/**
 * Whether the org can buy Pro: it has no subscription yet.
 *
 * @param summary - The org's billing.
 * @returns True when Checkout is the next step.
 */
function canUpgrade(summary: BillingSummary): boolean {
  return summary.status === null && summary.source === 'stripe';
}

/**
 * Renders the org's plan, its usage and the billing actions the signed-in
 * member's role allows. Owners and billing members can upgrade to Pro or open
 * the customer portal; everyone else only reads.
 *
 * @param props - The redirect.
 * @returns The page.
 */
export function BillingPage({ redirect }: BillingPageProps) {
  const api = useFlagvaneApi();
  const org = useRouteParam('org');
  const [params] = useSearchParams();
  const billing = usePolledQuery(({ signal }) => api.getBilling(org, { signal }), {
    queryKey: queryKeys.billing(org),
  });
  const orgs = usePolledQuery(({ signal }) => api.listMyOrgs({ signal }), {
    queryKey: queryKeys.myOrgs(),
  });
  const [pending, setPending] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const membership = orgs.data?.find((candidate) => candidate.orgId === org);
  const canManage = membership !== undefined && canInOrg(membership, 'billing:manage');
  const outcome = CHECKOUT_OUTCOMES[params.get(CHECKOUT_PARAM) ?? ''];
  const summary = billing.data;

  /**
   * Opens a Stripe session and sends the browser to it.
   *
   * @param start - Creates the session and resolves to its URL.
   * @param fallback - The message shown when the API gives none.
   */
  const openSession = (start: () => Promise<string>, fallback: string): void => {
    setPending(true);
    setActionError(null);
    start().then(redirect, (error: unknown) => {
      setActionError(errorMessage(error, fallback));
      setPending(false);
    });
  };

  return (
    <section>
      <h2>Billing</h2>
      <p>
        <Link to={orgPath(org)}>Back to projects</Link>
      </p>
      {outcome === undefined ? null : <p role="status">{outcome}</p>}
      <ErrorList
        messages={[
          ...(billing.error === null
            ? []
            : [errorMessage(billing.error, 'Billing could not be loaded.')]),
          ...(actionError === null ? [] : [actionError]),
        ]}
      />
      {billing.isLoading ? <p>Loading billing…</p> : null}
      {summary === null ? null : (
        <>
          <BillingStatusBanner summary={summary} />
          <h3>Plan: {summary.plan?.name ?? 'None'}</h3>
          <ul>
            {summary.plan?.limits.map((limit) => (
              <li key={limit.meter}>{describeLimit(limit)}</li>
            ))}
          </ul>
          {summary.usage.length === 0 ? null : (
            <UsageMeters usage={summary.usage} limits={summary.plan?.limits} />
          )}
          {canManage && canUpgrade(summary) ? (
            <button
              type="button"
              disabled={pending}
              onClick={() => {
                openSession(
                  () => api.createCheckoutSession(org, PRO_LOOKUP_KEY),
                  'Checkout could not be started.',
                );
              }}
            >
              Upgrade to Pro
            </button>
          ) : null}
          {canManage && summary.status !== null ? (
            <button
              type="button"
              disabled={pending}
              onClick={() => {
                openSession(
                  () => api.createPortalSession(org),
                  'The billing portal could not be opened.',
                );
              }}
            >
              Manage billing
            </button>
          ) : null}
          {orgs.data !== null && !canManage ? (
            <p>Only an owner or a billing member can change this organization’s plan.</p>
          ) : null}
        </>
      )}
    </section>
  );
}

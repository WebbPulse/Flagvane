/**
 * An org's billing: its plan and usage, the upgrade to Pro through Stripe
 * Checkout, and the Stripe customer portal for a subscribed org.
 */

import { errorMessage } from '@webbpulse/api-client';
import type { BillingSummary, LimitView, UsageView } from '@webbpulse/billing';
import {
  BillingProvider,
  BillingStatusBanner,
  CheckoutButton,
  ManageBillingButton,
  UsageMeters,
  useBilling,
  type UsageMetersMessages,
} from '@webbpulse/billing/react';
import { parseOrgId, type OrgId } from '@webbpulse/tenancy';
import { OrgProvider, usePermission } from '@webbpulse/tenancy/react';
import { buttonVariants, Spinner } from '@webbpulse/ui';
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { API_PREFIX } from '../api/flagvane';
import { CHECKOUT_PARAM, orgPath, useRouteParam } from '../routes';
import { ErrorList } from './ErrorList';

/** The Stripe price lookup key of the Pro plan. */
export const PRO_LOOKUP_KEY = 'flag_pro_monthly';

/** What the page says on returning from Checkout, by the `checkout` parameter's value. */
const CHECKOUT_OUTCOMES: Readonly<Record<string, string>> = {
  success: 'Thanks. Your Pro subscription starts as soon as Stripe confirms the payment.',
  cancelled: 'Checkout was cancelled. Nothing was charged.',
};

/** What each metered quantity is called on the page. */
const METER_NAMES: Readonly<Record<string, string>> = {
  'flag.evaluations': 'Flag evaluations this month',
};

/**
 * Formats one usage line's figure: the count, and the allowance when the plan has one.
 *
 * @param usage - The usage line.
 * @returns The figure, such as `2,500,000 of 10,000,000`.
 */
function formatUsage(usage: UsageView): string {
  const used = usage.used.toLocaleString('en-US');
  return usage.included === null ? used : `${used} of ${usage.included.toLocaleString('en-US')}`;
}

/** The usage meters' labels, overriding the shared defaults. */
const USAGE_MESSAGES: Partial<UsageMetersMessages> = {
  meter: (meter) => METER_NAMES[meter] ?? meter,
  amount: formatUsage,
};

/** Props of {@link BillingPage}. */
export interface BillingPageProps {
  /** Sends the browser to a Stripe page. */
  redirect: (url: string) => void;
}

/** Props of {@link BillingPanel}. */
interface BillingPanelProps {
  /** The org whose billing the panel shows. */
  org: OrgId;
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
 * @param props - The org and the redirect.
 * @returns The panel.
 */
function BillingPanel({ org, redirect }: BillingPanelProps) {
  const [params] = useSearchParams();
  const { summary, error } = useBilling(org);
  const canManage = usePermission('billing:manage', org);
  const [actionError, setActionError] = useState<string | null>(null);
  const outcome = CHECKOUT_OUTCOMES[params.get(CHECKOUT_PARAM) ?? ''];
  const actionClass = buttonVariants();

  return (
    <>
      {outcome === undefined ? null : <p role="status">{outcome}</p>}
      <ErrorList
        messages={[
          ...(error === undefined ? [] : [errorMessage(error, 'Billing could not be loaded.')]),
          ...(actionError === null ? [] : [actionError]),
        ]}
      />
      {summary === undefined && error === undefined ? <Spinner label="Loading billing" /> : null}
      {summary === undefined ? null : (
        <>
          <BillingStatusBanner summary={summary} />
          <h3>Plan: {summary.plan?.name ?? 'None'}</h3>
          <ul>
            {summary.plan?.limits.map((limit) => (
              <li key={limit.meter}>{describeLimit(limit)}</li>
            ))}
          </ul>
          {summary.usage.length === 0 ? null : (
            <UsageMeters
              usage={summary.usage}
              limits={summary.plan?.limits}
              messages={USAGE_MESSAGES}
            />
          )}
          {canUpgrade(summary) ? (
            <CheckoutButton
              orgId={org}
              lookupKey={PRO_LOOKUP_KEY}
              className={actionClass}
              redirect={redirect}
              onError={(failure) => {
                setActionError(errorMessage(failure, 'Checkout could not be started.'));
              }}
            >
              Upgrade to Pro
            </CheckoutButton>
          ) : null}
          {summary.status === null ? null : (
            <ManageBillingButton
              orgId={org}
              className={actionClass}
              redirect={redirect}
              onError={(failure) => {
                setActionError(errorMessage(failure, 'The billing portal could not be opened.'));
              }}
            />
          )}
          {canManage ? null : (
            <p>Only an owner or a billing member can change this organization’s plan.</p>
          )}
        </>
      )}
    </>
  );
}

/**
 * Renders the billing page of the org named by the route, loading the
 * signed-in user's orgs for the role checks and reading billing under the
 * Flagvane API's prefix.
 *
 * @param props - The redirect.
 * @returns The page.
 */
export function BillingPage({ redirect }: BillingPageProps) {
  const { http } = useFlagvaneApi();
  const org = parseOrgId(useRouteParam('org'));

  return (
    <section>
      <h2>Billing</h2>
      <p>
        <Link to={orgPath(org)}>Back to projects</Link>
      </p>
      <OrgProvider
        client={http}
        loading={<Spinner label="Loading billing" />}
        renderError={(failure) => (
          <ErrorList messages={[errorMessage(failure, 'Billing could not be loaded.')]} />
        )}
      >
        <BillingProvider basePath={API_PREFIX}>
          <BillingPanel org={org} redirect={redirect} />
        </BillingProvider>
      </OrgProvider>
    </section>
  );
}

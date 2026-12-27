/**
 * The terms of service, in plain language: who the agreement is with, what an
 * account holder agrees to, who owns the content, and the limits on what the
 * service promises.
 */

import { ContactLink, LegalList, LegalPage, LegalSection } from '@webbpulse/app-shell/legal';
import { Link } from 'react-router-dom';

import { PRIVACY_PATH } from '../../routes';
import { LEGAL_GOVERNING_STATE, LEGAL_PARTY } from '../legal/facts';
import {
  LEGAL_LIST_CLASS,
  LEGAL_PAGE_FRAME,
  LEGAL_SECTION_STYLE,
  useLegalDocumentTitle,
} from '../legal/frame';

/** The page's heading. */
const TITLE = 'Terms of Service';

/**
 * Renders the terms of service.
 *
 * @returns The page.
 */
export function TermsPage() {
  useLegalDocumentTitle(TITLE);
  return (
    <LegalPage
      {...LEGAL_PAGE_FRAME}
      title={TITLE}
      summary="The rules for using Flagvane, written to be read."
    >
      <LegalSection {...LEGAL_SECTION_STYLE} heading="1. Who we are">
        <p>
          Flagvane is run by {LEGAL_PARTY}. These terms are an agreement between you and that
          business, called &quot;we&quot; here. By creating an account or using Flagvane you agree
          to them. If you use Flagvane for an employer or client, you confirm that you may agree on
          their behalf. Questions go to <ContactLink />.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="2. The service is in development">
        <p>
          Flagvane is under active development. Features change, things break, and the service may
          be unavailable at times. It is offered as is, without any warranty, and there is no
          service level commitment. Give every flag a safe default in your own code, so your app
          keeps working when Flagvane cannot be reached.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="3. Your account">
        <LegalList className={LEGAL_LIST_CLASS}>
          <li>You must be at least 16 to use Flagvane.</li>
          <li>
            Give a real email address and keep your password and server SDK keys to yourself. You
            are responsible for what happens under your account.
          </li>
          <li>
            Tell us at <ContactLink /> if you think someone else has access to it.
          </li>
        </LegalList>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="4. Your content">
        <p>
          You and your organization own what you put into Flagvane: projects, flags, targeting rules
          and everything else. You give us permission only to store, process and deliver it, which
          is what running the service takes. Organization owners and admins decide who can join an
          organization.
        </p>
        <p>
          You are responsible for having the right to send us any personal data about the people who
          use your apps. Do not put secrets or sensitive personal data in flags or targeting rules:
          flags you make available to client-side SDKs can be read by anyone who uses your app.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="5. Acceptable use">
        <p>Do not use Flagvane to:</p>
        <LegalList className={LEGAL_LIST_CLASS}>
          <li>break the law or infringe someone else&apos;s rights;</li>
          <li>distribute malware, or send invitations to people who do not expect them;</li>
          <li>
            probe, overload or get around the limits and security of the service, other than
            reporting a vulnerability as the privacy policy describes;
          </li>
          <li>access organizations or data that are not yours.</li>
        </LegalList>
        <p>
          We may suspend or close an account or organization that does, and we will tell you why
          when we can.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="6. Plans and payment">
        <p>
          The Free plan costs nothing and has usage limits. If an organization buys a paid plan, the
          price and billing period are shown before it pays, payment is by card through Stripe, and
          the plan renews each period until it is cancelled.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="7. Ending your use">
        <p>
          You can stop using Flagvane at any time and ask for your account to be deleted, as the{' '}
          <Link to={PRIVACY_PATH}>Privacy Policy</Link> explains. We may wind the service down; if
          we do, we will give reasonable notice before it closes.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="8. Limits on liability">
        <p>
          To the extent the law allows, we are not liable for indirect or consequential losses, or
          for lost data, profits or business, arising from your use of the service.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="9. Governing law">
        <p>
          These terms are governed by the laws of the State of {LEGAL_GOVERNING_STATE}, United
          States.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="10. Changes">
        <p>
          When these terms change, the effective date above changes with them. Using Flagvane after
          a change means you accept the new terms.
        </p>
      </LegalSection>
    </LegalPage>
  );
}

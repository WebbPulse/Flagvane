/**
 * The privacy policy, in plain language: what Flagvane stores, where it runs,
 * who else touches the data, how long it is kept and how to delete it.
 */

import { ContactLink, LegalList, LegalPage, LegalSection } from '@webbpulse/app-shell/legal';
import { Link } from 'react-router-dom';

import { TERMS_PATH } from '../../routes';
import { LEGAL_PARTY } from '../legal/facts';
import {
  LEGAL_LIST_CLASS,
  LEGAL_PAGE_FRAME,
  LEGAL_SECTION_STYLE,
  useLegalDocumentTitle,
} from '../legal/frame';

/** The page's heading. */
const TITLE = 'Privacy Policy';

/**
 * Renders the privacy policy.
 *
 * @returns The page.
 */
export function PrivacyPage() {
  useLegalDocumentTitle(TITLE);
  return (
    <LegalPage
      {...LEGAL_PAGE_FRAME}
      title={TITLE}
      summary="What Flagvane collects, why, where it is kept, and how to get it deleted."
    >
      <LegalSection {...LEGAL_SECTION_STYLE} heading="1. Who runs Flagvane">
        <p>
          Flagvane is a feature flag service run by {LEGAL_PARTY}. &quot;We&quot; in this policy
          means that business. Questions go to <ContactLink />.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="2. What we collect">
        <LegalList className={LEGAL_LIST_CLASS}>
          <li>
            <strong>Account details:</strong> your email address, a display name taken from it,
            whether the address is verified, and a hash of your password. We never store the
            password itself.
          </li>
          <li>
            <strong>Sign-in records:</strong> for each session, when it started, the IP addresses it
            was used from, and the type of browser, operating system or client. Sign-in attempts
            (successful, failed and locked) are recorded against the email address and the IP
            address, with the type of device, to stop password guessing.
          </li>
          <li>
            <strong>Organizations:</strong> the organization&apos;s name, its members and their
            roles, and the email address of anyone a member invites.
          </li>
          <li>
            <strong>Flag configuration:</strong> the projects, environments, flags, variations and
            targeting rules you create. If you target a flag at individual people, the identifiers
            you type into the rule are stored with it. SDK keys are stored only as a hash.
          </li>
          <li>
            <strong>Usage counts:</strong> how many flag evaluations each organization makes per
            hour.
          </li>
          <li>
            <strong>Operational logs:</strong> requests to our API, with the IP address, browser or
            client name, path, result, and account and session identifiers, along with error
            reports. They keep the service running and secure.
          </li>
        </LegalList>
        <p>
          We use this data to provide, secure and support Flagvane. We do not use analytics,
          advertising or tracking tools, and we do not sell your data or share it for marketing.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="3. People who use our customers' apps">
        <p>
          An app that uses a Flagvane SDK can download its flag configuration and decide flags on
          its own, or ask our API to decide. When it asks our API, it sends the attributes the
          app&apos;s developer chose, such as a user id. We use them to answer that request and do
          not store them.
        </p>
        <p>
          Either way, a request that reaches our API leaves the IP address and client name in the
          operational logs. We handle this data for the customer whose app it is, so questions about
          an app belong with its developer first.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="4. Where it lives and who else touches it">
        <p>
          Flagvane runs on Amazon Web Services in the US West (Oregon) region. Data is encrypted in
          transit and at rest. The companies involved are:
        </p>
        <LegalList className={LEGAL_LIST_CLASS}>
          <li>
            <strong>Amazon Web Services:</strong> hosting, the database, file storage, and the
            verification, password reset and invitation emails, sent through Amazon SES. This site
            and the flag configuration SDKs download are delivered by Amazon CloudFront, which keeps
            copies in locations around the world.
          </li>
          <li>
            <strong>Stripe:</strong> only if an organization buys a paid plan. Stripe receives the
            organization&apos;s usage counts and takes the card details directly, and Flagvane never
            sees or stores card numbers.
          </li>
        </LegalList>
        <p>
          We give your data to no one else, unless the law requires it. Email you send to our
          contact address is handled by the email services we use to receive it.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="5. Cookies and browser storage">
        <p>
          Flagvane shows no cookie banner because everything it stores in your browser supports a
          feature you use:
        </p>
        <LegalList className={LEGAL_LIST_CLASS}>
          <li>One cookie keeps you signed in. Scripts on the page cannot read it.</li>
          <li>
            Session storage, which your browser clears when you close the tab, holds an invitation
            you opened until you accept it, and notes when a page had to reload itself after an
            update.
          </li>
          <li>
            Local storage holds the id of one of your organizations, saved when you open a billing
            page so the page can pick it again. It holds nothing else, is not shared with anyone,
            and stays until you clear this site&apos;s data in your browser.
          </li>
        </LegalList>
        <p>
          There are no analytics, advertising or third-party cookies, and fonts are served from
          Flagvane itself.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="6. How long we keep it">
        <LegalList className={LEGAL_LIST_CLASS}>
          <li>Account and organization data: until it is deleted, as the next section explains.</li>
          <li>
            Flags and projects: archiving one hides it but keeps it, until the organization is
            deleted.
          </li>
          <li>Session records: up to 90 days after you sign in.</li>
          <li>Sign-in attempts (successful, failed and locked): 30 days.</li>
          <li>
            Invitations: the invited address is kept until the invitation is accepted, revoked or
            replaced, or the organization is deleted. The link stops working after 7 days.
          </li>
          <li>Operational logs: 14 days.</li>
          <li>Database backups: up to 35 days.</li>
        </LegalList>
        <p>Expired records are removed automatically, usually within a few days of these limits.</p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="7. Deleting your data">
        <p>
          Email <ContactLink /> from the address on the account to have your account deleted, or, if
          you own an organization, to have the organization deleted. An owner can also delete an
          organization through the API.
        </p>
        <p>
          Deleting an organization permanently removes its projects, flags, SDK keys and published
          flag configuration. We keep a record of the organization&apos;s name, its identifiers and
          who belonged to it, so that its identifiers are never given to someone else. You can ask
          us to remove personal details from that record. Deleted data leaves the backups as they
          age out.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="8. Your rights">
        <p>
          You can ask for a copy of your data, a correction, or deletion at any time, wherever you
          live. Email <ContactLink /> and expect a reply within 30 days.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="9. Children">
        <p>
          Flagvane is not meant for anyone under 16, and we do not knowingly collect account data
          from them.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="10. Security">
        <p>
          If you find a security issue, please report it privately to <ContactLink /> with enough
          detail to reproduce it, and give us a reasonable chance to fix it before sharing it.
          Please do not access other people&apos;s data or disrupt the service while testing.
        </p>
      </LegalSection>

      <LegalSection {...LEGAL_SECTION_STYLE} heading="11. Changes">
        <p>
          When this policy changes, the effective date above changes with it. See also the{' '}
          <Link to={TERMS_PATH}>Terms of Service</Link>.
        </p>
      </LegalSection>
    </LegalPage>
  );
}

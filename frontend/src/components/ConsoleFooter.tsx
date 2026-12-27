/**
 * The footer under every page, signed in or not: who runs Flagvane, how to
 * reach them, and links to the terms and the privacy policy.
 */

import { ContactLink, LegalFooter, type LegalFooterLink } from '@webbpulse/app-shell/legal';
import { Link } from 'react-router-dom';

import { LEGAL_CONTACT_EMAIL, LEGAL_PARTY } from '../pages/legal/facts';
import { PRIVACY_PATH, TERMS_PATH } from '../routes';
import { PRODUCT_NAME } from './Brand';

/** The legal pages the footer links to, in order. */
const LEGAL_LINKS: readonly LegalFooterLink[] = [
  { href: TERMS_PATH, label: 'Terms of Service' },
  { href: PRIVACY_PATH, label: 'Privacy Policy' },
];

/**
 * Renders the footer.
 *
 * @returns The footer.
 */
export function ConsoleFooter() {
  return (
    <LegalFooter
      links={LEGAL_LINKS}
      classNames={{ footer: 'fv-footer', nav: 'fv-footer-nav' }}
      renderLink={(link) => <Link to={link.href}>{link.label}</Link>}
    >
      <p>
        {PRODUCT_NAME} is run by {LEGAL_PARTY}. Contact: <ContactLink email={LEGAL_CONTACT_EMAIL} />
      </p>
    </LegalFooter>
  );
}

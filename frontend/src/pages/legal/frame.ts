/**
 * Flagvane's dressing for the shared legal page frame from
 * `@webbpulse/app-shell/legal`: the effective date, the contact address, the
 * class names, and the document title the frame leaves to the product.
 */

import type { LegalPageProps, LegalSectionProps } from '@webbpulse/app-shell/legal';
import { useEffect } from 'react';

import { PRODUCT_NAME } from '../../components/Brand';
import { LEGAL_CONTACT_EMAIL, LEGAL_EFFECTIVE_DATE, LEGAL_EFFECTIVE_DATE_ISO } from './facts';

/** The props every Flagvane legal page passes to the shared `LegalPage`. */
export const LEGAL_PAGE_FRAME = {
  effectiveDate: LEGAL_EFFECTIVE_DATE,
  effectiveDateTime: LEGAL_EFFECTIVE_DATE_ISO,
  contactEmail: LEGAL_CONTACT_EMAIL,
  classNames: {
    article: 'fv-legal',
    header: 'fv-legal-header',
    effectiveDate: 'fv-legal-date',
    body: 'fv-legal-body',
  },
} satisfies Omit<LegalPageProps, 'title' | 'children'>;

/** The class names every Flagvane legal section passes to `LegalSection`. */
export const LEGAL_SECTION_STYLE = {
  className: 'fv-legal-section',
  headingClassName: 'fv-legal-heading',
  bodyClassName: 'fv-legal-section-body',
} satisfies Omit<LegalSectionProps, 'heading' | 'children'>;

/** The class name for a bulleted list inside a legal section. */
export const LEGAL_LIST_CLASS = 'fv-legal-list';

/**
 * Shows the page's title with the product name as the document title while the
 * page is mounted, and puts the previous title back when it unmounts.
 *
 * @param title - The page heading.
 */
export function useLegalDocumentTitle(title: string): void {
  useEffect(() => {
    const previous = document.title;
    document.title = `${title} | ${PRODUCT_NAME}`;
    return () => {
      document.title = previous;
    };
  }, [title]);
}

/**
 * The product's wordmark, kept in one place so a rebrand touches only
 * this file and the theme.
 */

import { Link } from 'react-router-dom';

/** The product's name as the console shows it. */
export const PRODUCT_NAME = 'Flagvane';

/**
 * Renders the product's wordmark as a link to the console's home.
 *
 * @returns The brand link.
 */
export function Brand() {
  return (
    <Link to="/" className="fv-brand-link">
      {PRODUCT_NAME}
    </Link>
  );
}

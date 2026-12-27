/**
 * The title row at the top of a console page.
 */

import type { ReactNode } from 'react';

/** Props of {@link PageHeader}. */
export interface PageHeaderProps {
  /** The page's heading. */
  title: ReactNode;
  /** A line under the heading, such as the item's key. */
  description?: ReactNode;
  /** The page's primary actions, shown on the heading's row. */
  actions?: ReactNode;
  /** Controls that narrow the page's content, such as search, on a row of their own. */
  toolbar?: ReactNode;
}

/**
 * Renders the page heading with its description and actions on one row, and
 * the toolbar row beneath when there is one.
 *
 * @param props - The heading, description, actions and toolbar.
 * @returns The header.
 */
export function PageHeader({ title, description, actions, toolbar }: PageHeaderProps) {
  return (
    <>
      <div className="fv-page-header">
        <div className="fv-page-header-text">
          <h2>{title}</h2>
          {description === undefined ? null : <p className="fv-page-description">{description}</p>}
        </div>
        {actions === undefined ? null : <div className="fv-page-actions">{actions}</div>}
      </div>
      {toolbar === undefined ? null : <div className="fv-toolbar">{toolbar}</div>}
    </>
  );
}

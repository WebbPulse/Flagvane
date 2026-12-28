/**
 * The header's links to the sections of the open org and project.
 */

import { Button, Menu, MenuItem, MenuLabel } from '@webbpulse/ui';
import { Fragment } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import type { NavLinkItem } from './nav-links';

/** Props of {@link SectionNav}. */
export interface SectionNavProps {
  /** The links to show, in order. */
  links: readonly NavLinkItem[];
}

/**
 * Renders the links as a row and as a menu. The stylesheet shows the row on
 * wide screens and the menu at phone width, hiding the other from everyone.
 *
 * @param props - The links.
 * @returns The navigation.
 */
export function SectionNav({ links }: SectionNavProps) {
  const navigate = useNavigate();
  const current = links.find((link) => link.current);
  const sections = [...new Set(links.map((link) => link.section))];
  return (
    <nav aria-label="Console" className="fv-nav">
      <ul className="fv-nav-links">
        {links.map((link) => (
          <li key={link.to}>
            <Link to={link.to} aria-current={link.current ? 'page' : undefined}>
              {link.label}
            </Link>
          </li>
        ))}
      </ul>
      <div className="fv-nav-menu">
        <Menu
          label="Sections"
          className="fv-scroll-menu"
          trigger={
            <Button
              variant="outline"
              size="sm"
              aria-label={current === undefined ? 'Sections' : `Sections: ${current.label}`}
            >
              {current?.label ?? 'Sections'}
            </Button>
          }
        >
          {sections.map((section) => (
            <Fragment key={section}>
              <MenuLabel>{section}</MenuLabel>
              {links
                .filter((link) => link.section === section)
                .map((link) => (
                  <MenuItem
                    key={link.to}
                    onSelect={() => {
                      void navigate(link.to);
                    }}
                  >
                    <span aria-current={link.current ? 'page' : undefined}>{link.label}</span>
                  </MenuItem>
                ))}
            </Fragment>
          ))}
        </Menu>
      </div>
    </nav>
  );
}

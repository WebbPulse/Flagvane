/**
 * The console shell: the product header above every page, with the scope
 * switchers, navigation and account menu while a session is held, and the
 * footer below it.
 */

import { useAuth } from '@webbpulse/auth/react';
import { Button, ThemeToggle } from '@webbpulse/ui';
import { Outlet, useLocation } from 'react-router-dom';

import { Brand } from './Brand';
import { ConsoleFooter } from './ConsoleFooter';
import { consoleNavEntries } from './nav/console-nav';
import { consoleScope, navLinks } from './nav/nav-links';
import { SectionNav } from './nav/SectionNav';
import { OrgSwitcher, ProjectSwitcher } from './ScopeSwitcher';
import { themeStore } from './theme-store';

/**
 * Renders the account area: the light and dark toggle and the sign-out button,
 * which stays a visible button because the shared e2e sign-in harness finds the
 * session by it.
 *
 * @returns The account area.
 */
function AccountArea() {
  const { isBusy, logout } = useAuth();
  return (
    <div className="fv-account">
      <ThemeToggle
        store={themeStore}
        variant="ghost"
        size="sm"
        getLabel={({ resolved }) =>
          resolved === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'
        }
      />
      <Button
        variant="outline"
        size="sm"
        loading={isBusy}
        onClick={() => {
          void logout();
        }}
      >
        Sign out
      </Button>
    </div>
  );
}

/**
 * Renders the header, the matched page beneath it and the footer.
 *
 * @returns The shell.
 */
export function Layout() {
  const { isAuthenticated } = useAuth();
  const { pathname } = useLocation();
  const { org, project } = consoleScope(pathname);
  return (
    <>
      <header className="fv-header">
        <div className="fv-header-inner">
          <h1 className="fv-brand">
            <Brand />
          </h1>
          {isAuthenticated && org !== undefined ? (
            <div className="fv-switchers">
              <OrgSwitcher org={org} />
              <span aria-hidden="true">/</span>
              <ProjectSwitcher org={org} project={project} />
            </div>
          ) : null}
          {isAuthenticated && org !== undefined ? (
            <SectionNav links={navLinks(consoleNavEntries(), pathname)} />
          ) : null}
          {isAuthenticated ? <AccountArea /> : null}
        </div>
      </header>
      <main className="fv-main">
        <Outlet />
      </main>
      <ConsoleFooter />
    </>
  );
}

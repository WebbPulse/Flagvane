/**
 * The console shell: the product header above every page, with the scope
 * switchers, navigation and account menu while a session is held, and the
 * footer below it.
 */

import { useAuth } from '@webbpulse/auth/react';
import { isOrgId } from '@webbpulse/tenancy';
import { Button } from '@webbpulse/ui';
import { NavLink, Outlet, useMatch } from 'react-router-dom';

import { billingPath, membersPath, projectPath, projectSettingsPath } from '../routes';
import { Brand } from './Brand';
import { ConsoleFooter } from './ConsoleFooter';
import { OrgSwitcher, ProjectSwitcher } from './ScopeSwitcher';

/** The org and project the current URL is scoped to. */
interface ConsoleScope {
  /** The org id, when the URL names a well-formed one. */
  org: string | undefined;
  /** The project key, when the URL names one inside the org. */
  project: string | undefined;
}

/**
 * Reads the org and project from the URL, which the shell sits above.
 *
 * @returns The scope.
 */
function useConsoleScope(): ConsoleScope {
  const orgMatch = useMatch('/orgs/:org/*');
  const projectMatch = useMatch('/orgs/:org/projects/:project/*');
  const org = orgMatch?.params.org;
  if (org === undefined || !isOrgId(org)) {
    return { org: undefined, project: undefined };
  }
  return { org, project: projectMatch?.params.project };
}

/**
 * Renders the account area, which holds the sign-out button. It stays a
 * visible button because the shared e2e sign-in harness finds the session by
 * it.
 *
 * @returns The account area.
 */
function AccountArea() {
  const { isBusy, logout } = useAuth();
  return (
    <div className="fv-account">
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
  const { org, project } = useConsoleScope();
  const onSettings = useMatch('/orgs/:org/projects/:project/settings') !== null;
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
            <nav aria-label="Console" className="fv-nav">
              {project === undefined ? null : (
                <>
                  <NavLink
                    to={projectPath(org, project)}
                    aria-current={onSettings ? false : 'page'}
                  >
                    Flags
                  </NavLink>
                  <NavLink to={projectSettingsPath(org, project)}>Settings</NavLink>
                </>
              )}
              <NavLink to={membersPath(org)}>Members</NavLink>
              <NavLink to={billingPath(org)}>Billing</NavLink>
            </nav>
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

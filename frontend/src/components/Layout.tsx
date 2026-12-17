/**
 * The console shell: the product header around every page, with a sign-out
 * button while a session is held.
 */

import { useAuth } from '@webbpulse/auth/react';
import { Button } from '@webbpulse/ui';
import { Link, Outlet } from 'react-router-dom';

/**
 * Renders the header and the matched page beneath it.
 *
 * @returns The shell.
 */
export function Layout() {
  const { isAuthenticated, isBusy, logout } = useAuth();
  return (
    <>
      <header>
        <h1>
          <Link to="/">Flagvane</Link>
        </h1>
        {isAuthenticated ? (
          <Button
            variant="ghost"
            size="sm"
            loading={isBusy}
            onClick={() => {
              void logout();
            }}
          >
            Sign out
          </Button>
        ) : null}
      </header>
      <main>
        <Outlet />
      </main>
    </>
  );
}

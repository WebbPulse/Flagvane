/**
 * The console shell: the product header around every page, with a sign-out
 * button while a session is held.
 */

import { useAuth } from '@webbpulse/auth/react';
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
          <button
            type="button"
            disabled={isBusy}
            onClick={() => {
              void logout();
            }}
          >
            Sign out
          </button>
        ) : null}
      </header>
      <main>
        <Outlet />
      </main>
    </>
  );
}

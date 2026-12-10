/**
 * The console shell: the product header around every page.
 */

import { Link, Outlet } from 'react-router-dom';

/**
 * Renders the header and the matched page beneath it.
 *
 * @returns The shell.
 */
export function Layout() {
  return (
    <>
      <header>
        <h1>
          <Link to="/">Flagvane</Link>
        </h1>
      </header>
      <main>
        <Outlet />
      </main>
    </>
  );
}

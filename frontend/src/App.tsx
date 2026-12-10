/**
 * Root component of the Flagvane console: the API client and the routes.
 */

import { Route, Routes } from 'react-router-dom';

import { FlagvaneApiContext } from './api/context';
import type { FlagvaneApi } from './api/flagvane';
import { FlagCreatePage } from './components/FlagCreatePage';
import { FlagEditPage } from './components/FlagEditPage';
import { FlagList } from './components/FlagList';
import { Layout } from './components/Layout';
import { OrgPicker } from './components/OrgPicker';
import { ProjectPicker } from './components/ProjectPicker';

/** Props of {@link App}. */
export interface AppProps {
  /** The management API every page reads and writes through. */
  api: FlagvaneApi;
}

/**
 * Renders the console's routes inside the shell. The caller supplies the router.
 *
 * @param props - The API client.
 * @returns The console.
 */
export function App({ api }: AppProps) {
  return (
    <FlagvaneApiContext value={api}>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<OrgPicker />} />
          <Route path="orgs/:org" element={<ProjectPicker />} />
          <Route path="orgs/:org/projects/:project" element={<FlagList />} />
          <Route path="orgs/:org/projects/:project/flags/new" element={<FlagCreatePage />} />
          <Route path="orgs/:org/projects/:project/flags/:flag" element={<FlagEditPage />} />
          <Route path="*" element={<p>Page not found.</p>} />
        </Route>
      </Routes>
    </FlagvaneApiContext>
  );
}

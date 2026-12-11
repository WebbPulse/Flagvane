/**
 * Renders the console at a path, for component tests.
 */

import { render, type RenderResult } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

import type { FlagvaneApi } from '../api/flagvane';
import { App } from '../App';
import { FAKE_API_BASE_URL, FakeIdentity } from './fake-auth';

/**
 * Renders the whole console over an API, starting at a path, with the identity
 * routes on the fake API's origin.
 *
 * @param api - The API the pages use.
 * @param path - The starting URL path.
 * @param identity - The identity service; defaults to one holding a session.
 * @param redirect - Receives the URLs the console sends the browser to.
 * @returns The render result.
 */
export function renderConsole(
  api: FlagvaneApi,
  path: string,
  identity: FakeIdentity = new FakeIdentity(true),
  redirect: (url: string) => void = () => undefined,
): RenderResult {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App
        api={api}
        auth={identity.client}
        identityOrigin={FAKE_API_BASE_URL}
        redirect={redirect}
      />
    </MemoryRouter>,
  );
}

/**
 * Renders the console at a path, for component tests.
 */

import { render, type RenderResult } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

import type { FlagvaneApi } from '../api/flagvane';
import { App } from '../App';

/**
 * Renders the whole console over an API, starting at a path.
 *
 * @param api - The API the pages use.
 * @param path - The starting URL path.
 * @returns The render result.
 */
export function renderConsole(api: FlagvaneApi, path: string): RenderResult {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App api={api} />
    </MemoryRouter>,
  );
}

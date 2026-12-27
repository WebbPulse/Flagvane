/**
 * Tests for the not-found page.
 */

import { cleanup, render, screen } from '@testing-library/react';
import axe from 'axe-core';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it } from 'vitest';

import { NOT_FOUND_HOME_LINK, NOT_FOUND_TITLE, NotFoundPage } from './NotFoundPage';

afterEach(cleanup);

/** Renders the not-found page inside a router. */
function renderNotFound(): HTMLElement {
  return render(
    <MemoryRouter>
      <main>
        <NotFoundPage />
      </main>
    </MemoryRouter>,
  ).container;
}

describe('NotFoundPage', () => {
  it('says the page was not found and links back to the org picker', () => {
    renderNotFound();

    expect(screen.getByRole('heading', { name: NOT_FOUND_TITLE })).toBeTruthy();
    expect(screen.getByRole('link', { name: NOT_FOUND_HOME_LINK }).getAttribute('href')).toBe('/');
  });

  it('has no accessibility violations', async () => {
    const container = renderNotFound();

    const results = await axe.run(container, { rules: { 'color-contrast': { enabled: false } } });

    expect(results.violations.map(({ id }) => id)).toEqual([]);
  });
});

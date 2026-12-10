/**
 * Tests for the console shell: the header, the org picker and the project picker.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { FakeFlagvaneApi, fakeProject } from './testing/fake-api';
import { renderConsole } from './testing/render';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

describe('App', () => {
  it('renders the product name as the page heading', () => {
    renderConsole(new FakeFlagvaneApi(), '/');

    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Flagvane');
  });

  it('opens the entered org and lists its projects', async () => {
    const api = new FakeFlagvaneApi().seed(fakeProject('web', 'Web app'), [], []);
    renderConsole(api, '/');

    fireEvent.change(screen.getByLabelText('Organization ID'), { target: { value: 'org-1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Open' }));

    const link = await screen.findByRole('link', { name: 'Web app' });
    expect(link.getAttribute('href')).toBe('/orgs/org-1/projects/web');
  });

  it('says when an org has no projects', async () => {
    renderConsole(new FakeFlagvaneApi(), '/orgs/org-1');

    expect(await screen.findByText('This organization has no projects yet.')).toBeTruthy();
  });

  it('renders a not found page for an unknown path', () => {
    renderConsole(new FakeFlagvaneApi(), '/nowhere');

    expect(screen.getByText('Page not found.')).toBeTruthy();
  });
});

/**
 * Tests for creating a flag.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { FAKE_ORG_ID, FakeFlagvaneApi, fakeEnvironment, fakeProject } from '../testing/fake-api';
import { renderConsole } from '../testing/render';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

/**
 * Builds an API holding one empty project with one environment.
 *
 * @returns The API.
 */
function seeded(): FakeFlagvaneApi {
  return new FakeFlagvaneApi().seed(
    fakeProject('web', 'Web app'),
    [fakeEnvironment('web', 'staging', 'Staging')],
    [],
  );
}

/**
 * Types into a labelled field.
 *
 * @param label - The field's label.
 * @param value - The text.
 */
function type(label: string, value: string): void {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

describe('FlagCreatePage', () => {
  it('creates a boolean flag and shows it, off, in the list', async () => {
    const api = seeded();
    const create = vi.spyOn(api, 'createFlag');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await screen.findByRole('link', { name: 'New flag' }));
    type('Key', 'dark-mode');
    type('Name', '  Dark mode ');
    type('Description', 'Night theme');
    type('Tags', 'ui, theme ui');
    fireEvent.click(screen.getByLabelText('Available to client-side SDKs'));
    fireEvent.click(screen.getByRole('button', { name: 'Create flag' }));

    const toggle = await screen.findByRole('switch', {
      name: 'Dark mode in Staging',
    });
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    expect(create).toHaveBeenCalledWith(FAKE_ORG_ID, 'web', {
      key: 'dark-mode',
      name: 'Dark mode',
      description: 'Night theme',
      kind: 'boolean',
      variations: [
        { value: true, name: 'On', description: '' },
        { value: false, name: 'Off', description: '' },
      ],
      defaults: { on_variation: 0, off_variation: 1 },
      client_side: true,
      tags: ['ui', 'theme'],
    });
  });

  it('refuses an invalid key and a blank name without calling the API', async () => {
    const api = seeded();
    const create = vi.spyOn(api, 'createFlag');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web/flags/new`);
    await screen.findByRole('heading', { name: 'New flag' });

    type('Key', '-bad key');
    type('Name', '   ');
    fireEvent.click(screen.getByRole('button', { name: 'Create flag' }));

    const problems = screen.getAllByRole('listitem').map((item) => item.textContent);
    expect(problems.some((problem) => problem?.startsWith('key:'))).toBe(true);
    expect(problems.some((problem) => problem?.startsWith('name:'))).toBe(true);
    expect(create).not.toHaveBeenCalled();
  });

  it.each(['archived', 'new', 'Archived', 'NEW'])(
    'refuses the reserved key %s without calling the API',
    async (key) => {
      const api = seeded();
      const create = vi.spyOn(api, 'createFlag');
      renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web/flags/new`);
      await screen.findByRole('heading', { name: 'New flag' });

      type('Key', key);
      type('Name', 'Dark mode');
      fireEvent.click(screen.getByRole('button', { name: 'Create flag' }));

      expect(screen.getAllByRole('listitem').map((item) => item.textContent)).toContain(
        'key: This key is reserved. Choose another key.',
      );
      expect(create).not.toHaveBeenCalled();
    },
  );

  it('shows the error and stays on the form when the API refuses', async () => {
    const api = seeded();
    vi.spyOn(api, 'createFlag').mockRejectedValue(new Error('boom'));
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web/flags/new`);
    await screen.findByRole('heading', { name: 'New flag' });

    type('Key', 'dark-mode');
    type('Name', 'Dark mode');
    fireEvent.click(screen.getByRole('button', { name: 'Create flag' }));

    expect((await screen.findByRole('alert')).textContent).toBe('The flag could not be created.');
    expect(screen.getByRole('heading', { name: 'New flag' })).toBeTruthy();
  });
});

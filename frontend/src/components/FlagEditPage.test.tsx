/**
 * Tests for editing and archiving a flag.
 */

import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import {
  FAKE_ORG_ID,
  FakeFlagvaneApi,
  fakeEnvironment,
  fakeFlag,
  fakeProject,
} from '../testing/fake-api';
import { renderConsole } from '../testing/render';

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
});

/**
 * Builds an API holding one project with one environment and two flags.
 *
 * @returns The API.
 */
function seeded(): FakeFlagvaneApi {
  return new FakeFlagvaneApi().seed(
    fakeProject('web', 'Web app'),
    [fakeEnvironment('web', 'staging', 'Staging')],
    [fakeFlag('web', 'new-checkout', 'New checkout'), fakeFlag('web', 'dark-mode', 'Dark mode')],
  );
}

/** The open archive confirmation and the button which opened it. */
interface ArchiveDialog {
  /** The dialog. */
  dialog: HTMLElement;
  /** The "Archive flag" button. */
  trigger: HTMLElement;
}

/**
 * Opens the archive confirmation of the flag on screen, from a focused button.
 *
 * @returns The dialog and its button.
 */
async function openArchiveDialog(): Promise<ArchiveDialog> {
  const trigger = await screen.findByRole('button', { name: 'Archive flag' });
  trigger.focus();
  fireEvent.click(trigger);
  const dialog = await screen.findByRole('dialog', { name: 'Archive new-checkout?' });
  return { dialog, trigger };
}

describe('FlagEditPage', () => {
  it('saves a new name and tags and returns to the list', async () => {
    const api = seeded();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web/flags/new-checkout`);

    fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'Checkout v2' } });
    fireEvent.change(screen.getByLabelText('Tags'), { target: { value: 'payments' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    expect(await screen.findByRole('link', { name: 'Checkout v2' })).toBeTruthy();
    expect(api.flags.get('web/new-checkout')).toMatchObject({
      name: 'Checkout v2',
      tags: ['payments'],
      version: 2,
    });
  });

  it('archives a flag, which drops it from the list', async () => {
    const api = seeded();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web/flags/new-checkout`);

    const { dialog } = await openArchiveDialog();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Archive' }));

    expect(await screen.findByRole('link', { name: 'Dark mode' })).toBeTruthy();
    await waitFor(() => {
      expect(screen.queryByRole('link', { name: 'New checkout' })).toBeNull();
    });
    expect(api.flags.get('web/new-checkout')?.archived).toBe(true);
  });

  it('names the flag and what archiving does before anything is archived', async () => {
    const api = seeded();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web/flags/new-checkout`);

    const { dialog } = await openArchiveDialog();

    expect(dialog.textContent).toContain('new-checkout stops serving in every environment');
    expect(dialog.contains(document.activeElement)).toBe(true);
    expect(api.flags.get('web/new-checkout')?.archived).toBe(false);
  });

  it.each([
    {
      how: 'Cancel',
      dismiss: (dialog: HTMLElement) =>
        fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' })),
    },
    {
      how: 'Escape',
      dismiss: (dialog: HTMLElement) => fireEvent.keyDown(dialog, { key: 'Escape' }),
    },
  ])('keeps the flag and returns focus to the button on $how', async ({ dismiss }) => {
    const api = seeded();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web/flags/new-checkout`);

    const { dialog, trigger } = await openArchiveDialog();
    dismiss(dialog);

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    await waitFor(() => {
      expect(document.activeElement).toBe(trigger);
    });
    expect(api.flags.get('web/new-checkout')).toMatchObject({ archived: false, version: 1 });
  });

  it('says in the dialog why archiving failed, and forgets it on cancel', async () => {
    const api = seeded();
    api.archiveFlag = () => Promise.reject(new Error('offline'));
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web/flags/new-checkout`);

    const { dialog } = await openArchiveDialog();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Archive' }));
    expect((await within(dialog).findByRole('alert')).textContent).toBeTruthy();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    const reopened = await openArchiveDialog();
    expect(within(reopened.dialog).queryByRole('alert')).toBeNull();
  });

  it('shows the saved name in a list it was opened from', async () => {
    const api = seeded();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await screen.findByRole('link', { name: 'New checkout' }));
    fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'Checkout v2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    expect(await screen.findByRole('link', { name: 'Checkout v2' })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'New checkout' })).toBeNull();
  });

  it('drops an archived flag from a list it was opened from', async () => {
    const api = seeded();
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await screen.findByRole('link', { name: 'New checkout' }));
    const { dialog } = await openArchiveDialog();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Archive' }));

    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Archive flag' })).toBeNull();
    });
    expect(await screen.findByRole('link', { name: 'Dark mode' })).toBeTruthy();
    await waitFor(() => {
      expect(screen.queryByRole('link', { name: 'New checkout' })).toBeNull();
    });
  });

  it('shows the API error when the flag does not exist', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web/flags/missing`);

    expect((await screen.findByRole('alert')).textContent).toBeTruthy();
  });
});

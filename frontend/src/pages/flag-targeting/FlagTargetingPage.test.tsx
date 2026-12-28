/**
 * Tests for the targeting page: loading, editing targets and defaults, saving,
 * refusals, conflicts, leaving with unsaved changes and read-only access.
 */

import { ApiError } from '@webbpulse/api-client';
import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import type { OrgRole } from '@webbpulse/tenancy';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { BrowserRouter } from 'react-router-dom';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import type { FlagEnvironment, Targeting } from '../../api/schemas';
import { App } from '../../App';
import { flagTargetingPath, projectPath } from '../../routes';
import {
  DEFAULT_TARGETING,
  FAKE_ORG_ID,
  FakeFlagvaneApi,
  fakeEnvironment,
  fakeFlag,
  fakeOrg,
  fakeProject,
} from '../../testing/fake-api';
import { FAKE_API_BASE_URL, FakeIdentity } from '../../testing/fake-auth';
import { renderConsole } from '../../testing/render';

beforeAll(() => {
  Element.prototype.scrollIntoView = () => undefined;
});

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
  vi.restoreAllMocks();
});

/** The seeded flag's targeting page in staging. */
const PATH = flagTargetingPath(FAKE_ORG_ID, 'web', 'new-checkout', 'staging');

/** Targeting that uses every part the page edits or keeps. */
const FULL_TARGETING: Targeting = {
  off_variation: 1,
  fallthrough: {
    variation: null,
    rollout: {
      variations: [
        { variation: 0, weight: 25_000 },
        { variation: 1, weight: 75_000 },
      ],
      bucket_by: null,
      context_kind: null,
    },
  },
  targets: [
    { values: ['user-1', 'user-2'], variation: 0, context_kind: null },
    { values: ['user-1'], variation: 1, context_kind: 'device' },
  ],
  rules: [{ id: 'rule-1', clauses: [], variation: 1, rollout: null }],
  prerequisites: [{ key: 'dark-mode', variation: 0 }],
};

/**
 * Builds an org whose project holds one flag, a staging and a production
 * environment.
 *
 * @param role - The signed-in user's role.
 * @returns The API.
 */
function seeded(role: OrgRole = 'member'): FakeFlagvaneApi {
  return new FakeFlagvaneApi()
    .seedOrgs(fakeOrg(FAKE_ORG_ID, 'Acme', role))
    .seed(
      fakeProject('web', 'Web app'),
      [
        fakeEnvironment('web', 'staging', 'Staging'),
        fakeEnvironment('web', 'production', 'Production'),
      ],
      [fakeFlag('web', 'new-checkout', 'New checkout')],
    );
}

/**
 * Saves targeting in staging the way another user would, behind the page's
 * back.
 *
 * @param api - The API.
 * @param targeting - The targeting.
 */
async function configure(api: FakeFlagvaneApi, targeting: Targeting): Promise<void> {
  const { version } = await api.getFlagEnvironment(FAKE_ORG_ID, 'web', 'new-checkout', 'staging');
  await api.putFlagEnvironment(FAKE_ORG_ID, 'web', 'new-checkout', 'staging', {
    version,
    on: true,
    targeting,
  });
}

/**
 * Reads what the API holds for the flag.
 *
 * @param api - The API.
 * @param environment - The environment.
 * @returns The saved configuration, if any.
 */
function saved(api: FakeFlagvaneApi, environment = 'staging'): FlagEnvironment | undefined {
  return api.configs.get(`web/new-checkout/${environment}`);
}

/** Waits until the form can be edited. */
async function editable(): Promise<void> {
  await screen.findByRole('button', { name: 'Save changes' });
}

/** Saves the form. */
function save(): void {
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
}

/**
 * Chooses an option of a select with the keyboard.
 *
 * @param trigger - The select.
 * @param option - The option's label.
 */
async function choose(trigger: HTMLElement, option: string): Promise<void> {
  trigger.focus();
  fireEvent.keyDown(trigger, { key: 'ArrowDown' });
  fireEvent.keyDown(await screen.findByRole('option', { name: option }), { key: 'Enter' });
  await waitFor(() => {
    expect(screen.queryByRole('listbox')).toBeNull();
  });
}

/**
 * Finds a target's fields.
 *
 * @param number - The target's number on the page, from 1.
 * @returns Queries within it.
 */
function target(number: number) {
  return within(screen.getByRole('group', { name: `Target ${String(number)}` }));
}

/**
 * Types a target's context keys.
 *
 * @param number - The target's number on the page.
 * @param keys - The text.
 */
function typeKeys(number: number, keys: string): void {
  fireEvent.change(target(number).getByRole('textbox', { name: 'Context keys' }), {
    target: { value: keys },
  });
}

/**
 * Has the API refuse the next saves.
 *
 * @param api - The API.
 * @param details - The fields it names.
 */
function refuse(api: FakeFlagvaneApi, details: { field: string; message: string }[]): void {
  vi.spyOn(api, 'putFlagEnvironment').mockRejectedValue(
    new ApiError({
      status: 422,
      statusText: 'Unprocessable Entity',
      body: {
        success: false,
        status: 422,
        message: 'The request is invalid.',
        request_id: 'req-fake',
        details,
      },
      url: 'fake',
      method: 'PUT',
    }),
  );
}

describe('loading', () => {
  it('shows a skeleton, then the saved targeting', async () => {
    const api = seeded();
    await configure(api, FULL_TARGETING);
    renderConsole(api, PATH);

    expect(await screen.findByRole('status', { name: 'Loading targeting' })).toBeTruthy();
    await editable();

    expect(screen.getByRole('switch', { name: 'On in Staging' }).ariaChecked).toBe('true');
    expect(target(1).getByRole('textbox')).toHaveProperty('value', 'user-1\nuser-2');
    expect(target(1).getByRole('combobox').textContent).toContain('On (true)');
    expect(target(2).getByText(/of context kind device/)).toBeTruthy();
    expect(
      screen.getByRole('combobox', { name: 'When no target or rule matches' }).textContent,
    ).toContain('Percentage rollout');
    expect(screen.getByRole('combobox', { name: 'When the flag is off' }).textContent).toContain(
      'Off (false)',
    );
    expect(screen.getByText(/1 rule and 1 prerequisite here/)).toBeTruthy();
  });

  it('says when the flag cannot be loaded', async () => {
    renderConsole(seeded(), flagTargetingPath(FAKE_ORG_ID, 'web', 'gone', 'staging'));

    expect(await screen.findByRole('button', { name: /retry|try again/i })).toBeTruthy();
    expect(screen.queryByRole('form', { name: 'Targeting' })).toBeNull();
  });

  it('is linked from the flag list and the flag page', async () => {
    renderConsole(seeded(), projectPath(FAKE_ORG_ID, 'web'));

    fireEvent.click(
      await screen.findByRole('link', { name: 'Targeting of New checkout in Production' }),
    );
    await editable();
    expect(screen.getByRole('switch', { name: 'On in Production' })).toBeTruthy();

    fireEvent.click(screen.getByRole('link', { name: 'New checkout' }));
    fireEvent.click(await screen.findByRole('link', { name: 'Staging' }));
    expect(await screen.findByRole('switch', { name: 'On in Staging' })).toBeTruthy();
  });
});

describe('editing and saving', () => {
  it('turns the flag on, targets keys and changes the defaults in one save', async () => {
    const api = seeded();
    renderConsole(api, PATH);
    await editable();

    fireEvent.click(screen.getByRole('switch', { name: 'On in Staging' }));
    fireEvent.click(screen.getByRole('button', { name: 'Add target' }));
    typeKeys(1, ' user-1 \n\nuser-2\n');
    await choose(target(1).getByRole('combobox', { name: 'Variation' }), 'Off (false)');
    await choose(
      screen.getByRole('combobox', { name: 'When no target or rule matches' }),
      'Off (false)',
    );
    await choose(screen.getByRole('combobox', { name: 'When the flag is off' }), 'On (true)');
    expect(screen.getByText('Unsaved changes')).toBeTruthy();
    save();

    expect(await screen.findByText('Targeting saved.')).toBeTruthy();
    expect(saved(api)).toMatchObject({
      on: true,
      version: 1,
      targeting: {
        off_variation: 0,
        fallthrough: { variation: 1, rollout: null },
        targets: [{ values: ['user-1', 'user-2'], variation: 1, context_kind: null }],
      },
    });
    expect(screen.queryByText('Unsaved changes')).toBeNull();
  });

  it('keeps the rollout, rules, prerequisites and untouched targets as they were', async () => {
    const api = seeded();
    const padded: Targeting = {
      ...FULL_TARGETING,
      targets: [...FULL_TARGETING.targets, { values: [' odd '], variation: 0, context_kind: null }],
    };
    await configure(api, padded);
    renderConsole(api, PATH);
    await editable();

    fireEvent.click(target(1).getByRole('button', { name: 'Remove target 1' }));
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Add target' }));
    save();

    await screen.findByText('Targeting saved.');
    expect(saved(api)?.targeting).toEqual({ ...padded, targets: padded.targets.slice(1) });
  });

  it('can go back to the saved rollout after choosing a variation', async () => {
    const api = seeded();
    await configure(api, FULL_TARGETING);
    renderConsole(api, PATH);
    await editable();
    const fallthrough = screen.getByRole('combobox', { name: 'When no target or rule matches' });

    await choose(fallthrough, 'On (true)');
    expect(screen.getByText('Unsaved changes')).toBeTruthy();
    await choose(fallthrough, 'Percentage rollout, as saved');

    expect(screen.queryByText('Unsaved changes')).toBeNull();
  });

  it('confirms a save in production first', async () => {
    const api = seeded();
    renderConsole(api, flagTargetingPath(FAKE_ORG_ID, 'web', 'new-checkout', 'production'));
    await editable();
    await screen.findByRole('switch', { name: 'On in Production' });

    fireEvent.click(screen.getByRole('switch', { name: 'On in Production' }));
    save();
    const dialog = await screen.findByRole('dialog', { name: 'Save targeting in Production?' });
    expect(saved(api, 'production')).toBeUndefined();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));

    await screen.findByText('Targeting saved.');
    expect(saved(api, 'production')?.on).toBe(true);
  });

  it('discards the changes when asked to', async () => {
    renderConsole(seeded(), PATH);
    await editable();
    fireEvent.click(screen.getByRole('button', { name: 'Add target' }));

    fireEvent.click(screen.getByRole('button', { name: 'Discard' }));

    expect(screen.getByText('No context keys are targeted.')).toBeTruthy();
    expect(screen.queryByText('Unsaved changes')).toBeNull();
  });
});

describe('refusals', () => {
  it('refuses an empty target and a key targeted twice before calling the API', async () => {
    const api = seeded();
    const put = vi.spyOn(api, 'putFlagEnvironment');
    renderConsole(api, PATH);
    await editable();
    fireEvent.click(screen.getByRole('button', { name: 'Add target' }));
    fireEvent.click(screen.getByRole('button', { name: 'Add target' }));
    typeKeys(1, 'user-1');

    save();
    expect(target(2).getByText('Enter at least one context key.')).toBeTruthy();
    typeKeys(2, 'user-1');
    save();

    expect(target(2).getByText('user-1 is already in target 1.')).toBeTruthy();
    expect(target(2).getByRole('textbox').getAttribute('aria-invalid')).toBe('true');
    expect(target(1).getByRole('textbox').getAttribute('aria-invalid')).toBe('false');
    expect(put).not.toHaveBeenCalled();
  });

  it('shows the errors the API gives beside the fields they name', async () => {
    const api = seeded();
    await configure(api, FULL_TARGETING);
    refuse(api, [
      { field: 'targeting.targets.1.variation', message: 'Bad variation.' },
      { field: 'targeting.targets.0.values.1', message: 'Bad key.' },
      { field: 'targeting.fallthrough.rollout.variations.0', message: 'Bad rollout.' },
      { field: 'targeting.off_variation', message: 'Bad off variation.' },
      { field: 'targeting.rules.0.clauses.0', message: 'Bad rule.' },
    ]);
    renderConsole(api, PATH);
    await editable();
    fireEvent.click(screen.getByRole('switch', { name: 'On in Staging' }));
    save();

    expect(await screen.findByText('Bad rule.')).toBeTruthy();
    const described = (control: HTMLElement) =>
      (control.getAttribute('aria-describedby') ?? '')
        .split(' ')
        .map((id) => document.getElementById(id)?.textContent)
        .join(' ');
    expect(described(target(2).getByRole('combobox'))).toContain('Bad variation.');
    expect(described(target(1).getByRole('textbox'))).toContain('Bad key.');
    expect(
      described(screen.getByRole('combobox', { name: 'When no target or rule matches' })),
    ).toContain('Bad rollout.');
    expect(described(screen.getByRole('combobox', { name: 'When the flag is off' }))).toContain(
      'Bad off variation.',
    );
  });

  it('refuses to overwrite someone else’s change, then reloads it', async () => {
    const api = seeded();
    renderConsole(api, PATH);
    await editable();
    fireEvent.click(screen.getByRole('button', { name: 'Add target' }));
    typeKeys(1, 'mine');
    await configure(api, {
      ...DEFAULT_TARGETING,
      targets: [{ values: ['theirs'], variation: 0, context_kind: null }],
    });

    save();
    expect(await screen.findByText(/^Someone else changed this targeting/)).toBeTruthy();
    expect(target(1).getByRole('textbox')).toHaveProperty('value', 'mine');
    fireEvent.click(screen.getByRole('button', { name: 'Reload targeting' }));

    await waitFor(() => {
      expect(target(1).getByRole('textbox')).toHaveProperty('value', 'theirs');
    });
    expect(screen.queryByText(/^Someone else changed/)).toBeNull();
    expect(saved(api)?.targeting.targets[0]?.values).toEqual(['theirs']);
  });
});

describe('leaving with unsaved changes', () => {
  it('asks before following a link, and stays when told to', async () => {
    renderConsole(seeded(), PATH);
    await editable();
    fireEvent.click(screen.getByRole('button', { name: 'Add target' }));

    fireEvent.click(screen.getByRole('link', { name: 'New checkout' }));
    let dialog = await screen.findByRole('dialog', { name: 'Leave without saving?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Keep editing' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(screen.getByRole('group', { name: 'Target 1' })).toBeTruthy();

    fireEvent.click(screen.getByRole('link', { name: 'New checkout' }));
    dialog = await screen.findByRole('dialog', { name: 'Leave without saving?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Discard changes' }));
    expect(await screen.findByRole('heading', { name: 'Edit flag' })).toBeTruthy();
  });

  it('names an environment that is behind the first page', async () => {
    const api = seeded();
    api.pageSize = 1;
    renderConsole(api, flagTargetingPath(FAKE_ORG_ID, 'web', 'new-checkout', 'production'));

    expect(await screen.findByRole('switch', { name: 'On in Production' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /load more/i })).toBeNull();
  });

  it('asks before switching environment, and not without changes', async () => {
    renderConsole(seeded(), PATH);
    await editable();
    const switcher = screen.getByRole('combobox', { name: 'Environment' });
    await choose(switcher, 'Production');
    await screen.findByRole('switch', { name: 'On in Production' });

    fireEvent.click(screen.getByRole('switch', { name: 'On in Production' }));
    await choose(screen.getByRole('combobox', { name: 'Environment' }), 'Staging');
    const dialog = await screen.findByRole('dialog', { name: 'Leave without saving?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Discard changes' }));

    const toggle = await screen.findByRole('switch', { name: 'On in Staging' });
    expect(toggle.getAttribute('aria-checked')).toBe('false');
  });

  it('asks before going back and before the tab closes', async () => {
    window.history.replaceState(null, '', projectPath(FAKE_ORG_ID, 'web'));
    render(
      <BrowserRouter>
        <App
          api={seeded()}
          auth={new FakeIdentity(true).client}
          identityOrigin={FAKE_API_BASE_URL}
          redirect={() => undefined}
        />
      </BrowserRouter>,
    );
    fireEvent.click(
      await screen.findByRole('link', { name: 'Targeting of New checkout in Staging' }),
    );
    await editable();
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Add target' }));
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(false);

    window.history.back();
    const dialog = await screen.findByRole('dialog', { name: 'Leave without saving?' });
    await waitFor(() => {
      expect(window.location.pathname).toBe(PATH);
    });
    expect(screen.getByText('Unsaved changes')).toBeTruthy();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Discard changes' }));

    expect(await screen.findByRole('heading', { name: 'Flags' })).toBeTruthy();
    expect(window.location.pathname).toBe(projectPath(FAKE_ORG_ID, 'web'));
  });
});

describe('access', () => {
  it('shows a viewer the targeting without the controls', async () => {
    const api = seeded('viewer');
    await configure(api, FULL_TARGETING);
    renderConsole(api, PATH);

    expect(await screen.findByText(/^Your role can view this targeting/)).toBeTruthy();
    expect(target(1).getByRole('textbox').hasAttribute('readonly')).toBe(true);
    expect(screen.queryByRole('button', { name: 'Save changes' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Add target' })).toBeNull();
  });

  it('shows an archived flag without the controls', async () => {
    const api = seeded();
    api.flags.set('web/new-checkout', {
      ...fakeFlag('web', 'new-checkout', 'New checkout'),
      archived: true,
    });
    renderConsole(api, PATH);

    expect(await screen.findByText('This flag is archived.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Save changes' })).toBeNull();
  });

  it('has no axe violations, with errors shown and with the dialog open', async () => {
    const api = seeded();
    await configure(api, FULL_TARGETING);
    renderConsole(api, PATH);
    const options = { rules: { 'color-contrast': { enabled: false } } };
    await editable();
    fireEvent.click(screen.getByRole('button', { name: 'Add target' }));
    save();
    await screen.findByText('Enter at least one context key.');
    expect((await axe.run(document.body, options)).violations).toEqual([]);

    fireEvent.click(screen.getByRole('link', { name: 'New checkout' }));
    const dialog = await screen.findByRole('dialog');
    expect((await axe.run(dialog, options)).violations).toEqual([]);
  });
});
